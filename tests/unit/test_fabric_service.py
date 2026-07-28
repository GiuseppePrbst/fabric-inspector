"""Fabric workspace allowlist tests with a synthetic adapter."""

from fabric_inspector.errors import CapabilityUnavailableError, ResourceNotFoundError
from fabric_inspector.models import FabricItem, FabricWorkspace, FabricWorkspaceInput
from fabric_inspector.services.fabric import FabricService
from fabric_inspector.settings import Settings


class FakeFabricAdapter:
    """Synthetic read-only Fabric adapter."""

    def list_workspaces(self, *, limit: int = 1000) -> tuple[list[FabricWorkspace], bool]:
        del limit
        return (
            [
                FabricWorkspace(id="allowed-id", display_name="Allowed Workspace"),
                FabricWorkspace(id="other-id", display_name="Other Workspace"),
            ],
            False,
        )

    def list_items(
        self,
        workspace_id: str,
        *,
        limit: int = 1000,
    ) -> tuple[list[FabricItem], bool]:
        del limit
        return (
            [
                FabricItem(
                    id="item-id",
                    workspace_id=workspace_id,
                    display_name="Synthetic Lakehouse",
                    item_type="Lakehouse",
                )
            ],
            False,
        )

    def get_item(self, workspace_id: str, item_id: str) -> FabricItem:
        return FabricItem(
            id=item_id,
            workspace_id=workspace_id,
            display_name="Synthetic Item",
            item_type="Notebook",
        )

    def list_folders(
        self,
        workspace_id: str,
        *,
        limit: int = 1000,
    ) -> tuple[list[FabricItem], bool]:
        del limit
        return (
            [
                FabricItem(
                    id="folder-id",
                    workspace_id=workspace_id,
                    display_name="Synthetic Folder",
                    item_type="Folder",
                )
            ],
            False,
        )

    def relations(
        self,
        workspace_id: str,
        item_id: str,
        *,
        direction: str,
        limit: int = 1000,
    ) -> tuple[list[dict[str, object]], bool]:
        del workspace_id, item_id, direction, limit
        return [], False


def test_exact_workspace_allowlist_filters_and_resolves() -> None:
    service = FabricService(
        Settings(workspace_name_allowlist="Allowed Workspace"),
        FakeFabricAdapter(),
    )

    listed = service.list_workspaces()
    items = service.list_items(FabricWorkspaceInput())

    assert [item.display_name for item in listed.workspaces] == ["Allowed Workspace"]
    assert items.workspace.id == "allowed-id"
    assert [item.item_type for item in items.items] == ["Folder", "Lakehouse"]


def test_workspace_outside_allowlist_is_rejected() -> None:
    service = FabricService(
        Settings(workspace_name_allowlist="Allowed Workspace"),
        FakeFabricAdapter(),
    )

    try:
        service.resolve_workspace("Other Workspace")
    except CapabilityUnavailableError:
        pass
    else:
        raise AssertionError("Expected allowlist rejection")


def test_missing_exact_workspace_is_explicit() -> None:
    service = FabricService(
        Settings(workspace_name_allowlist="Missing Workspace"),
        FakeFabricAdapter(),
    )

    try:
        service.resolve_workspace(None)
    except ResourceNotFoundError:
        pass
    else:
        raise AssertionError("Expected missing workspace error")
