"""MCP server composition root."""

from mcp.server.fastmcp import FastMCP

from fabric_inspector.composition import build_services
from fabric_inspector.logging import configure_logging, get_logger
from fabric_inspector.settings import Settings
from fabric_inspector.tools.fabric import register_fabric_tools
from fabric_inspector.tools.graph import register_graph_tools
from fabric_inspector.tools.onelake import register_onelake_tools
from fabric_inspector.tools.sql import register_sql_tools
from fabric_inspector.tools.system import register_system_tools


def create_server(settings: Settings | None = None) -> FastMCP:
    """Build a configured MCP server without opening external connections."""
    services = build_services(settings)
    configure_logging(services.settings.log_level)

    server = FastMCP("fabric-inspector", json_response=True)
    register_system_tools(server, services.system)
    register_onelake_tools(server, services.onelake)
    register_sql_tools(server, services.sql)
    register_fabric_tools(server, services.fabric)
    register_graph_tools(server, services.graph)
    return server


def run() -> None:
    """Run the local MCP server using stdio transport."""
    server = create_server()
    get_logger().info("server_starting", transport="stdio")
    server.run(transport="stdio")
