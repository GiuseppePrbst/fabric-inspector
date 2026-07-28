"""DuckDB cache and graph tests using synthetic metadata only."""

from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from fabric_inspector.adapters.local_onelake import LocalOneLakeAdapter
from fabric_inspector.errors import ResourceNotFoundError
from fabric_inspector.graph.repository import GraphRepository
from fabric_inspector.graph.service import GraphService
from fabric_inspector.models import GraphEdge, GraphNode, SqlInventoryItem
from fabric_inspector.services.fabric import FabricService
from fabric_inspector.services.onelake import OneLakeService
from fabric_inspector.settings import Settings


def test_inventory_upsert_keeps_only_latest_snapshot(tmp_path: Path) -> None:
    repository = GraphRepository(tmp_path / "graph.duckdb")
    first = datetime(2026, 1, 1, tzinfo=UTC)
    second = datetime(2026, 1, 2, tzinfo=UTC)
    repository.save_inventory(
        [SqlInventoryItem(schema="alpha", name="old_table", kind="table")],
        first,
    )
    repository.save_inventory(
        [
            SqlInventoryItem(
                schema="beta",
                name="current_table",
                kind="table",
                column_count=4,
            )
        ],
        second,
    )

    cached = repository.load_inventory(limit=100)

    assert [(item.schema_name, item.name) for item in cached] == [("beta", "current_table")]
    assert cached[0].source_status == "cache"
    assert cached[0].column_count == 4


def test_graph_deduplicates_cycles_and_bounds_neighborhood(tmp_path: Path) -> None:
    repository = GraphRepository(tmp_path / "graph.duckdb")
    when = datetime.now(tz=UTC)
    nodes = [
        GraphNode(
            id=f"node:{name}",
            node_type="Table",
            name=name,
            origin="detected",
            detected_at=when,
        )
        for name in ("a", "b", "c")
    ]
    edges = [
        GraphEdge(
            id=f"edge:{source}:{target}",
            source_id=f"node:{source}",
            target_id=f"node:{target}",
            relation_type="DEPENDS_ON",
            method="synthetic",
            origin="detected",
            confidence=1,
            detected_at=when,
        )
        for source, target in (("a", "b"), ("b", "c"), ("c", "a"))
    ]
    repository.upsert_nodes(nodes + nodes)
    repository.upsert_edges(edges + edges)

    graph = repository.neighborhood(
        "node:b",
        direction="both",
        depth=3,
        limit=100,
    )

    assert {item.id for item in graph.nodes} == {"node:a", "node:b", "node:c"}
    assert len(graph.edges) == 3


def test_missing_graph_node_is_explicit(tmp_path: Path) -> None:
    repository = GraphRepository(tmp_path / "graph.duckdb")

    with pytest.raises(ResourceNotFoundError):
        repository.neighborhood(
            "missing",
            direction="both",
            depth=1,
            limit=10,
        )


def test_local_sql_scan_persists_references_not_content(tmp_path: Path) -> None:
    (tmp_path / "lineage.sql").write_text(
        "SELECT id FROM synthetic.source_table",
        encoding="utf-8",
    )
    settings = Settings(
        onelake_local_path_windows=tmp_path,
        db_path=tmp_path / "graph.duckdb",
        sources_linked=False,
    )
    repository = GraphRepository(settings.db_path)
    service = GraphService(
        repository,
        cast(FabricService, object()),
        settings,
        OneLakeService(LocalOneLakeAdapter(settings)),
    )

    node_count, edge_count = service._scan_local_sql(datetime.now(tz=UTC))
    matches = repository.search_nodes("lineage.sql", node_type="File", limit=10)

    assert node_count == 2
    assert edge_count == 1
    assert len(matches) == 1
    assert "SELECT id" not in matches[0].model_dump_json()
