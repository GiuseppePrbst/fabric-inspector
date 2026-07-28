"""Read-only Fabric Core MCP tools."""

from typing import Any

from mcp.server.fastmcp import FastMCP

from fabric_inspector.models import (
    FabricItemInput,
    FabricSearchInput,
    FabricWorkspaceInput,
    ToolResponse,
)
from fabric_inspector.responses import failure, success
from fabric_inspector.services.fabric import FabricService


def register_fabric_tools(mcp: FastMCP, service: FabricService) -> None:
    """Register read-only Fabric Core metadata tools."""

    @mcp.tool()
    def fabric_list_workspaces(
        request: FabricWorkspaceInput | None = None,
    ) -> ToolResponse[Any]:
        """List configured and allowlisted Fabric workspaces."""
        try:
            return success(service.list_workspaces(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def fabric_list_items(request: FabricWorkspaceInput) -> ToolResponse[Any]:
        """List items in one exact allowlisted workspace."""
        try:
            return success(service.list_items(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def fabric_get_item(request: FabricItemInput) -> ToolResponse[Any]:
        """Get safe properties for one Fabric item."""
        try:
            return success(service.get_item(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def fabric_search_items(request: FabricSearchInput) -> ToolResponse[Any]:
        """Search bounded item metadata in one workspace."""
        try:
            return success(service.search_items(request))
        except Exception as exc:
            return failure(exc)
