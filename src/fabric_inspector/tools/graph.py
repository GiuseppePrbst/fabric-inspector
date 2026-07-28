"""Technical graph MCP tools."""

from typing import Any

from mcp.server.fastmcp import FastMCP

from fabric_inspector.graph.service import GraphService
from fabric_inspector.models import (
    GraphExportInput,
    GraphQueryInput,
    GraphScanInput,
    GraphSearchInput,
    ToolResponse,
)
from fabric_inspector.responses import failure, success


def register_graph_tools(mcp: FastMCP, service: GraphService) -> None:
    """Register bounded graph scan, query, impact, and export tools."""

    @mcp.tool()
    def graph_scan_workspace(request: GraphScanInput) -> ToolResponse[Any]:
        """Explicitly scan allowlisted Fabric metadata and official beta relations."""
        try:
            return success(service.scan_workspace(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def graph_search_nodes(request: GraphSearchInput) -> ToolResponse[Any]:
        """Search cached graph nodes."""
        try:
            return success(service.search(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def graph_get_upstream(request: GraphQueryInput) -> ToolResponse[Any]:
        """Get bounded upstream lineage."""
        try:
            return success(service.upstream(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def graph_get_downstream(request: GraphQueryInput) -> ToolResponse[Any]:
        """Get bounded downstream lineage."""
        try:
            return success(service.downstream(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def graph_get_impact(request: GraphQueryInput) -> ToolResponse[Any]:
        """Get bounded bidirectional impact context."""
        try:
            return success(service.impact(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def graph_export_json(request: GraphQueryInput) -> ToolResponse[Any]:
        """Export bounded graph context as JSON."""
        try:
            return success(service.export(GraphExportInput(**request.model_dump(), format="json")))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def graph_export_mermaid(request: GraphQueryInput) -> ToolResponse[Any]:
        """Export bounded graph context as Mermaid."""
        try:
            return success(
                service.export(GraphExportInput(**request.model_dump(), format="mermaid"))
            )
        except Exception as exc:
            return failure(exc)
