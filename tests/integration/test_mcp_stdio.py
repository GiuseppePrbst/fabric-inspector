"""MCP stdio smoke test."""

import asyncio
import os
import sys
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED_TOOLS = {
    "system_health",
    "config_show_safe",
    "connections_list",
    "onelake_status",
    "onelake_list",
    "onelake_file_info",
    "onelake_read_text",
    "onelake_inspect_parquet",
    "onelake_inspect_delta",
    "sql_list_connections",
    "sql_list_schemas",
    "sql_list_tables",
    "sql_list_views",
    "sql_describe_object",
    "sql_sample_table",
    "sql_profile_table",
    "sql_query_readonly",
    "sql_validate_query",
    "sql_audit_table",
    "fabric_list_workspaces",
    "fabric_list_items",
    "fabric_get_item",
    "fabric_search_items",
    "graph_scan_workspace",
    "graph_search_nodes",
    "graph_get_upstream",
    "graph_get_downstream",
    "graph_get_impact",
    "graph_export_json",
    "graph_export_mermaid",
}


def make_synthetic_delta(root: Path) -> None:
    log = root / "_delta_log"
    log.mkdir(parents=True)
    log.joinpath("00000000000000000000.json").write_text(
        "\n".join(
            (
                '{"protocol":{"minReaderVersion":1,"minWriterVersion":2}}',
                '{"metaData":{"id":"00000000-0000-0000-0000-000000000001",'
                '"format":{"provider":"parquet","options":{}},'
                '"schemaString":"{\\"type\\":\\"struct\\",\\"fields\\":[{\\"name\\":\\"id\\",'
                '\\"type\\":\\"long\\",\\"nullable\\":true,\\"metadata\\":{}}]}",'
                '"partitionColumns":[],"configuration":{},"createdTime":0}}',
                '{"add":{"path":"part-00000.parquet","partitionValues":{},"size":1,'
                '"modificationTime":0,"dataChange":true}}',
            )
        ),
        encoding="utf-8",
    )


def test_server_lists_tools_and_answers_health(tmp_path: Path) -> None:
    pq.write_table(pa.table({"id": [1]}), tmp_path / "synthetic.parquet")
    make_synthetic_delta(tmp_path / "synthetic_delta")

    async def exercise_server() -> None:
        environment = os.environ.copy()
        environment["ONELAKE_LOCAL_PATH_WINDOWS"] = str(tmp_path)
        environment["LOCALAPPDATA"] = str(tmp_path / "local")
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "fabric_inspector"],
            env=environment,
        )
        async with stdio_client(parameters) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert {tool.name for tool in tools.tools} == EXPECTED_TOOLS
            result = await session.call_tool("system_health", {})
            assert result.isError is False
            assert result.structuredContent is not None
            assert result.structuredContent["status"] == "ok"
            assert result.structuredContent["data"]["status"] == "degraded"
            parquet = await session.call_tool(
                "onelake_inspect_parquet",
                {"request": {"path": "synthetic.parquet"}},
            )
            delta = await session.call_tool(
                "onelake_inspect_delta",
                {"request": {"path": "synthetic_delta"}},
            )
            assert parquet.isError is False
            assert parquet.structuredContent is not None
            assert parquet.structuredContent["data"]["row_count"] == 1
            assert delta.isError is False
            assert delta.structuredContent is not None
            assert delta.structuredContent["data"]["version"] == 0

    asyncio.run(exercise_server())
