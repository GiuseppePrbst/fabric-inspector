"""System MCP tools."""

from typing import Any

from mcp.server.fastmcp import FastMCP

from fabric_inspector.models import ToolResponse
from fabric_inspector.responses import failure, success
from fabric_inspector.services.system import SystemService


def register_system_tools(mcp: FastMCP, service: SystemService) -> None:
    """Register stable system and configuration tools."""

    @mcp.tool()
    def system_health() -> ToolResponse[Any]:
        """Report server health and explicit capability availability."""
        try:
            return success(service.health())
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def config_show_safe() -> ToolResponse[Any]:
        """Show limits and configured flags without exposing sensitive values."""
        try:
            return success(service.safe_config())
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def connections_list() -> ToolResponse[Any]:
        """List configured logical connections without connecting to them."""
        try:
            return success(service.connections())
        except Exception as exc:
            return failure(exc)
