"""Local OneLake MCP tools."""

from typing import Any

from mcp.server.fastmcp import FastMCP

from fabric_inspector.models import (
    OneLakeListInput,
    OneLakePathInput,
    OneLakeReadTextInput,
    ToolResponse,
)
from fabric_inspector.responses import failure, success
from fabric_inspector.services.onelake import OneLakeService


def register_onelake_tools(mcp: FastMCP, service: OneLakeService) -> None:
    """Register bounded, read-only local OneLake tools."""

    @mcp.tool()
    def onelake_status() -> ToolResponse[Any]:
        """Check local OneLake path availability without reading file content."""
        try:
            return success(service.status())
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def onelake_list(request: OneLakeListInput) -> ToolResponse[Any]:
        """List bounded OneLake metadata below the configured root."""
        try:
            return success(service.list_entries(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def onelake_file_info(request: OneLakePathInput) -> ToolResponse[Any]:
        """Return metadata for one relative OneLake path."""
        try:
            return success(service.file_info(request.path))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def onelake_read_text(request: OneLakeReadTextInput) -> ToolResponse[Any]:
        """Read a small local UTF-8 text file under configured limits."""
        try:
            return success(service.read_text(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def onelake_inspect_parquet(request: OneLakePathInput) -> ToolResponse[Any]:
        """Inspect a local Parquet footer without loading data rows."""
        try:
            return success(service.inspect_parquet(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def onelake_inspect_delta(request: OneLakePathInput) -> ToolResponse[Any]:
        """Inspect a local Delta transaction log without loading data rows."""
        try:
            return success(service.inspect_delta(request))
        except Exception as exc:
            return failure(exc)
