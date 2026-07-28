"""Fabric REST tests with synthetic HTTP responses only."""

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from fabric_inspector.adapters.fabric_rest import FabricRestAdapter
from fabric_inspector.errors import CapabilityUnavailableError
from fabric_inspector.settings import Settings


class FakeCredential:
    """Return a synthetic in-memory token."""

    def get_token(self, *scopes: str) -> Any:
        assert scopes
        return SimpleNamespace(token="synthetic-token")


def adapter() -> FabricRestAdapter:
    value = FabricRestAdapter(Settings(workspace_name_allowlist="Synthetic Workspace"))
    value._credential = FakeCredential()  # type: ignore[assignment]
    return value


def test_workspace_pagination_uses_get_only(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_get(url: str, **kwargs: Any) -> httpx.Response:
        del kwargs
        calls.append(url)
        if len(calls) == 1:
            return httpx.Response(
                200,
                json={
                    "value": [{"id": "w1", "displayName": "Synthetic Workspace"}],
                    "continuationUri": "https://api.fabric.microsoft.com/v1/workspaces?page=2",
                },
            )
        return httpx.Response(
            200,
            json={"value": [{"id": "w2", "displayName": "Second Workspace"}]},
        )

    monkeypatch.setattr(httpx, "get", fake_get)

    workspaces, truncated = adapter().list_workspaces()

    assert [item.id for item in workspaces] == ["w1", "w2"]
    assert truncated is False
    assert all(url.startswith("https://api.fabric.microsoft.com/v1/") for url in calls)


def test_permission_failure_is_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *args, **kwargs: httpx.Response(403, json={"error": "synthetic"}),
    )

    with pytest.raises(CapabilityUnavailableError, match="permission"):
        adapter().list_workspaces()


def test_external_continuation_url_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *args, **kwargs: httpx.Response(
            200,
            json={
                "value": [],
                "continuationUri": "https://example.invalid/exfiltrate",
            },
        ),
    )

    with pytest.raises(CapabilityUnavailableError, match="pagination"):
        adapter().list_workspaces()
