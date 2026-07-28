"""Transport-neutral read-only Fabric Core service."""

from typing import Protocol

from fabric_inspector.errors import CapabilityUnavailableError, ResourceNotFoundError
from fabric_inspector.models import (
    FabricItem,
    FabricItemInput,
    FabricItemListData,
    FabricSearchInput,
    FabricWorkspace,
    FabricWorkspaceInput,
    FabricWorkspaceListData,
)
from fabric_inspector.settings import Settings


class FabricAdapter(Protocol):
    """Read-only Fabric Core adapter contract."""

    def list_workspaces(self, *, limit: int = 1000) -> tuple[list[FabricWorkspace], bool]: ...

    def list_items(
        self, workspace_id: str, *, limit: int = 1000
    ) -> tuple[list[FabricItem], bool]: ...

    def list_folders(
        self, workspace_id: str, *, limit: int = 1000
    ) -> tuple[list[FabricItem], bool]: ...

    def get_item(self, workspace_id: str, item_id: str) -> FabricItem: ...

    def relations(
        self,
        workspace_id: str,
        item_id: str,
        *,
        direction: str,
        limit: int = 1000,
    ) -> tuple[list[dict[str, object]], bool]: ...


class FabricService:
    """Apply exact workspace allowlists around Fabric Core reads."""

    def __init__(self, settings: Settings, adapter: FabricAdapter) -> None:
        self._settings = settings
        self._adapter = adapter

    def list_workspaces(
        self,
        request: FabricWorkspaceInput | None = None,
    ) -> FabricWorkspaceListData:
        """List only workspaces admitted by configured IDs or exact names."""
        workspaces, truncated = self._adapter.list_workspaces()
        allowed = [item for item in workspaces if self._is_allowed(item)]
        if request and request.workspace_name:
            allowed = [item for item in allowed if item.display_name == request.workspace_name]
        return FabricWorkspaceListData(workspaces=allowed, truncated=truncated)

    def list_items(self, request: FabricWorkspaceInput) -> FabricItemListData:
        """List items in one uniquely resolved workspace."""
        workspace = self.resolve_workspace(request.workspace_name)
        items, truncated = self._adapter.list_items(workspace.id)
        folders, folders_truncated = self._adapter.list_folders(workspace.id)
        return FabricItemListData(
            workspace=workspace,
            items=[*folders, *items],
            truncated=truncated or folders_truncated,
        )

    def get_item(self, request: FabricItemInput) -> FabricItem:
        """Get one item from an allowed workspace."""
        workspace = self.resolve_workspace(request.workspace_name)
        return self._adapter.get_item(workspace.id, request.item_id)

    def search_items(self, request: FabricSearchInput) -> FabricItemListData:
        """Search item names and types locally after a bounded list call."""
        result = self.list_items(FabricWorkspaceInput(workspace_name=request.workspace_name))
        needle = request.search.casefold()
        items = [
            item
            for item in result.items
            if needle in item.display_name.casefold()
            and (request.item_type is None or item.item_type == request.item_type)
        ]
        return result.model_copy(
            update={
                "items": items[: request.limit],
                "truncated": result.truncated or len(items) > request.limit,
            }
        )

    def resolve_workspace(self, name: str | None) -> FabricWorkspace:
        """Require one exact allowed workspace match."""
        selected_name = name
        if selected_name is None:
            if len(self._settings.workspace_names) != 1:
                raise CapabilityUnavailableError(
                    "Configure one exact FABRIC_WORKSPACE_NAME_ALLOWLIST entry"
                )
            selected_name = self._settings.workspace_names[0]
        if self._settings.workspace_names and selected_name not in self._settings.workspace_names:
            raise CapabilityUnavailableError("Workspace name is not allowlisted")
        workspaces, _ = self._adapter.list_workspaces()
        matches = [
            item
            for item in workspaces
            if item.display_name == selected_name and self._is_allowed(item)
        ]
        if len(matches) != 1:
            if not matches:
                raise ResourceNotFoundError("Exact workspace name was not found or is not visible")
            raise CapabilityUnavailableError("Workspace name is not unique")
        return matches[0]

    def relations(
        self,
        workspace_id: str,
        item_id: str,
        *,
        direction: str,
    ) -> list[dict[str, object]]:
        """Read beta lineage relationships for one allowed workspace item."""
        values, _ = self._adapter.relations(
            workspace_id,
            item_id,
            direction=direction,
        )
        return values

    def _is_allowed(self, workspace: FabricWorkspace) -> bool:
        ids = self._settings.workspace_ids
        names = self._settings.workspace_names
        if not ids and not names:
            return False
        return (not ids or workspace.id in ids) and (not names or workspace.display_name in names)
