"""Read-only Fabric SQL MCP tools."""

from typing import Any

from mcp.server.fastmcp import FastMCP

from fabric_inspector.models import (
    SqlCatalogInput,
    SqlConnectionInput,
    SqlObjectInput,
    SqlProfileInput,
    SqlQueryInput,
    SqlSampleInput,
    SqlTableAuditInput,
    ToolResponse,
)
from fabric_inspector.responses import failure, success
from fabric_inspector.services.sql import SqlService


def register_sql_tools(mcp: FastMCP, service: SqlService) -> None:
    """Register stable, bounded, read-only SQL tools."""

    @mcp.tool()
    def sql_list_connections(request: SqlConnectionInput | None = None) -> ToolResponse[Any]:
        """Check the configured Fabric SQL connection manually."""
        del request
        try:
            return success(service.health())
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def sql_list_schemas(request: SqlCatalogInput) -> ToolResponse[Any]:
        """List visible SQL schemas under a bounded limit."""
        try:
            return success(service.catalog(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def sql_list_tables(request: SqlCatalogInput) -> ToolResponse[Any]:
        """List visible SQL tables under a bounded limit."""
        try:
            return success(service.catalog(request, kind="table"))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def sql_list_views(request: SqlCatalogInput) -> ToolResponse[Any]:
        """List visible SQL views under a bounded limit."""
        try:
            return success(service.catalog(request, kind="view"))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def sql_describe_object(request: SqlObjectInput) -> ToolResponse[Any]:
        """Describe columns and an authorized view definition."""
        try:
            return success(service.describe(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def sql_sample_table(request: SqlSampleInput) -> ToolResponse[Any]:
        """Return a bounded sample with sensitive columns excluded by default."""
        try:
            return success(service.sample(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def sql_profile_table(request: SqlProfileInput) -> ToolResponse[Any]:
        """Return bounded sample statistics and optional exact count."""
        try:
            return success(service.profile(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def sql_audit_table(request: SqlTableAuditInput) -> ToolResponse[Any]:
        """Explicitly measure exact rows and an optional selected freshness column."""
        try:
            return success(service.audit_table(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def sql_query_readonly(request: SqlQueryInput) -> ToolResponse[Any]:
        """Validate and execute one strictly read-only, bounded T-SQL query."""
        try:
            return success(service.query(request))
        except Exception as exc:
            return failure(exc)

    @mcp.tool()
    def sql_validate_query(request: SqlQueryInput) -> ToolResponse[Any]:
        """Validate and safely normalize T-SQL without connecting."""
        try:
            return success(service.validate(request))
        except Exception as exc:
            return failure(exc)
