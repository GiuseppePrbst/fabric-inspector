"""Read-only Microsoft Fabric Core REST adapter."""

from __future__ import annotations

from time import sleep
from typing import Any
from urllib.parse import urlparse

import httpx
from azure.core.exceptions import ClientAuthenticationError
from azure.identity import InteractiveBrowserCredential

from fabric_inspector.errors import CapabilityUnavailableError, ResourceNotFoundError
from fabric_inspector.models import FabricItem, FabricWorkspace
from fabric_inspector.settings import Settings

_BASE_URL = "https://api.fabric.microsoft.com/v1"
_SCOPES = (
    "https://api.fabric.microsoft.com/Workspace.Read.All",
    "https://api.fabric.microsoft.com/Item.Read.All",
)


class FabricRestAdapter:
    """Call only allowlisted Fabric Core GET endpoints."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._credential: InteractiveBrowserCredential | None = None

    def list_workspaces(self, *, limit: int = 1000) -> tuple[list[FabricWorkspace], bool]:
        """List workspaces visible to the interactive identity."""
        values, truncated = self._paginate("/workspaces", limit=limit)
        return (
            [
                FabricWorkspace(
                    id=str(item["id"]),
                    display_name=str(item.get("displayName", "")),
                    description=_optional_text(item.get("description")),
                    workspace_type=_optional_text(item.get("type")),
                )
                for item in values
            ],
            truncated,
        )

    def list_items(
        self,
        workspace_id: str,
        *,
        limit: int = 1000,
    ) -> tuple[list[FabricItem], bool]:
        """List workspace items without requesting definitions."""
        values, truncated = self._paginate(
            f"/workspaces/{workspace_id}/items",
            limit=limit,
        )
        return (
            [
                FabricItem(
                    id=str(item["id"]),
                    workspace_id=workspace_id,
                    display_name=str(item.get("displayName", "")),
                    item_type=str(item.get("type", "Unknown")),
                    description=_optional_text(item.get("description")),
                    folder_id=_optional_text(item.get("folderId")),
                )
                for item in values
            ],
            truncated,
        )

    def list_folders(
        self,
        workspace_id: str,
        *,
        limit: int = 1000,
    ) -> tuple[list[FabricItem], bool]:
        """List workspace folders as safe catalog items."""
        values, truncated = self._paginate(
            f"/workspaces/{workspace_id}/folders",
            limit=limit,
        )
        return (
            [
                FabricItem(
                    id=str(item["id"]),
                    workspace_id=workspace_id,
                    display_name=str(item.get("displayName", "")),
                    item_type="Folder",
                    folder_id=_optional_text(item.get("parentFolderId")),
                )
                for item in values
            ],
            truncated,
        )

    def get_item(self, workspace_id: str, item_id: str) -> FabricItem:
        """Get safe properties for one item."""
        item = self._get(f"/workspaces/{workspace_id}/items/{item_id}")
        return FabricItem(
            id=str(item["id"]),
            workspace_id=workspace_id,
            display_name=str(item.get("displayName", "")),
            item_type=str(item.get("type", "Unknown")),
            description=_optional_text(item.get("description")),
            folder_id=_optional_text(item.get("folderId")),
        )

    def relations(
        self,
        workspace_id: str,
        item_id: str,
        *,
        direction: str,
        limit: int = 1000,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Read official beta upstream or downstream relations."""
        relation = "upstreamRelations" if direction == "upstream" else "downstreamRelations"
        return self._paginate(
            f"/workspaces/{workspace_id}/items/{item_id}/{relation}",
            limit=limit,
        )

    def _paginate(self, path: str, *, limit: int) -> tuple[list[dict[str, Any]], bool]:
        values: list[dict[str, Any]] = []
        next_url: str | None = f"{_BASE_URL}{path}"
        while next_url and len(values) < limit:
            payload = self._request_url(next_url)
            page = payload.get("value", [])
            if not isinstance(page, list):
                raise CapabilityUnavailableError("Fabric REST returned an invalid response")
            values.extend(item for item in page if isinstance(item, dict))
            continuation = payload.get("continuationUri")
            next_url = str(continuation) if continuation else None
        return values[:limit], bool(next_url or len(values) > limit)

    def _get(self, path: str) -> dict[str, Any]:
        return self._request_url(f"{_BASE_URL}{path}")

    def _request_url(self, url: str) -> dict[str, Any]:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.netloc != "api.fabric.microsoft.com":
            raise CapabilityUnavailableError("Fabric REST pagination URL was rejected")
        token = self._get_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        for attempt in range(2):
            try:
                response = httpx.get(
                    url,
                    headers=headers,
                    timeout=self._settings.fabric_rest_timeout_seconds,
                )
            except httpx.HTTPError as exc:
                raise CapabilityUnavailableError("Fabric REST network request failed") from exc
            if response.status_code == 429 and attempt == 0:
                retry_after = min(_retry_after(response), 5)
                if retry_after:
                    sleep(retry_after)
                continue
            if response.status_code == 404:
                raise ResourceNotFoundError("Fabric resource was not found")
            if response.status_code in {401, 403}:
                raise CapabilityUnavailableError("Fabric REST permission or consent is unavailable")
            if response.status_code >= 400:
                raise CapabilityUnavailableError("Fabric REST request failed")
            try:
                payload = response.json()
            except ValueError as exc:
                raise CapabilityUnavailableError("Fabric REST returned invalid JSON") from exc
            if not isinstance(payload, dict):
                raise CapabilityUnavailableError("Fabric REST returned an invalid response")
            return payload
        raise CapabilityUnavailableError("Fabric REST rate limit was reached")

    def _get_token(self) -> str:
        if self._credential is None:
            options: dict[str, str] = {}
            if self._settings.tenant_id:
                options["tenant_id"] = self._settings.tenant_id
            if self._settings.client_id:
                options["client_id"] = self._settings.client_id
            self._credential = InteractiveBrowserCredential(**options)
        try:
            return self._credential.get_token(*_SCOPES).token
        except ClientAuthenticationError as exc:
            raise CapabilityUnavailableError(
                "Microsoft Entra browser sign-in or consent was not completed"
            ) from exc


def _optional_text(value: object) -> str | None:
    return str(value) if value not in {None, ""} else None


def _retry_after(response: httpx.Response) -> int:
    try:
        return max(0, int(response.headers.get("Retry-After", "0")))
    except ValueError:
        return 0
