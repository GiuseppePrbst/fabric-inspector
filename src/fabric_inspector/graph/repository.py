"""DuckDB repository for latest metadata and graph state."""

import hashlib
import json
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from fabric_inspector.errors import ResourceNotFoundError
from fabric_inspector.models import (
    GraphEdge,
    GraphNeighborhood,
    GraphNode,
    SqlInventoryItem,
    SqlTableAuditData,
)


class GraphRepository:
    """Persist only latest catalog metadata, metrics, nodes, and edges."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> duckdb.DuckDBPyConnection:
        return duckdb.connect(str(self._path))

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS table_inventory (
                    id VARCHAR PRIMARY KEY,
                    schema_name VARCHAR NOT NULL,
                    object_name VARCHAR NOT NULL,
                    kind VARCHAR NOT NULL,
                    observed_at TIMESTAMPTZ NOT NULL,
                    catalog_created_at TIMESTAMPTZ,
                    catalog_modified_at TIMESTAMPTZ,
                    column_count INTEGER NOT NULL,
                    temporal_column_count INTEGER NOT NULL,
                    subdomain VARCHAR,
                    subdomain_origin VARCHAR,
                    exact_row_count BIGINT,
                    freshness_column VARCHAR,
                    data_freshness_at TIMESTAMPTZ,
                    metrics_measured_at TIMESTAMPTZ,
                    upstream_count INTEGER NOT NULL,
                    downstream_count INTEGER NOT NULL,
                    hygiene_signals_json VARCHAR NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_nodes (
                    id VARCHAR PRIMARY KEY,
                    node_type VARCHAR NOT NULL,
                    name VARCHAR NOT NULL,
                    qualified_name VARCHAR,
                    workspace_id VARCHAR,
                    origin VARCHAR NOT NULL,
                    detected_at TIMESTAMPTZ NOT NULL,
                    updated_at TIMESTAMPTZ,
                    metadata_json VARCHAR NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_edges (
                    id VARCHAR PRIMARY KEY,
                    source_id VARCHAR NOT NULL,
                    target_id VARCHAR NOT NULL,
                    relation_type VARCHAR NOT NULL,
                    evidence VARCHAR,
                    method VARCHAR NOT NULL,
                    origin VARCHAR NOT NULL,
                    confidence DOUBLE NOT NULL,
                    detected_at TIMESTAMPTZ NOT NULL,
                    metadata_json VARCHAR NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS graph_state (
                    state_key VARCHAR PRIMARY KEY,
                    observed_at TIMESTAMPTZ NOT NULL
                )
                """
            )

    def save_inventory(self, items: list[SqlInventoryItem], observed_at: datetime) -> None:
        """Replace live catalog snapshot while retaining latest explicit metrics."""
        with self._connect() as connection:
            connection.begin()
            for item in items:
                item_id = _inventory_id(item.schema_name, item.name)
                connection.execute(
                    """
                    INSERT INTO table_inventory VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        schema_name = excluded.schema_name,
                        object_name = excluded.object_name,
                        kind = excluded.kind,
                        observed_at = excluded.observed_at,
                        catalog_created_at = excluded.catalog_created_at,
                        catalog_modified_at = excluded.catalog_modified_at,
                        column_count = excluded.column_count,
                        temporal_column_count = excluded.temporal_column_count,
                        subdomain = excluded.subdomain,
                        subdomain_origin = excluded.subdomain_origin,
                        exact_row_count = COALESCE(
                            excluded.exact_row_count, table_inventory.exact_row_count
                        ),
                        freshness_column = COALESCE(
                            excluded.freshness_column, table_inventory.freshness_column
                        ),
                        data_freshness_at = COALESCE(
                            excluded.data_freshness_at, table_inventory.data_freshness_at
                        ),
                        metrics_measured_at = COALESCE(
                            excluded.metrics_measured_at, table_inventory.metrics_measured_at
                        ),
                        upstream_count = excluded.upstream_count,
                        downstream_count = excluded.downstream_count,
                        hygiene_signals_json = excluded.hygiene_signals_json
                    """,
                    [
                        item_id,
                        item.schema_name,
                        item.name,
                        item.kind,
                        observed_at,
                        item.catalog_created_at,
                        item.catalog_modified_at,
                        item.column_count,
                        item.temporal_column_count,
                        item.subdomain,
                        item.subdomain_origin,
                        item.exact_row_count,
                        item.freshness_column,
                        item.data_freshness_at,
                        item.metrics_measured_at,
                        item.upstream_count,
                        item.downstream_count,
                        json.dumps(item.hygiene_signals),
                    ],
                )
            connection.execute(
                "DELETE FROM table_inventory WHERE observed_at < ?",
                [observed_at],
            )
            connection.commit()
        self._save_sql_structure(items, observed_at)

    def _save_sql_structure(
        self,
        items: list[SqlInventoryItem],
        observed_at: datetime,
    ) -> None:
        """Persist detected schema/table containment from the SQL catalog."""
        nodes: list[GraphNode] = []
        edges: list[GraphEdge] = []
        for schema in sorted({item.schema_name for item in items}):
            nodes.append(
                GraphNode(
                    id=f"sql:schema:{schema}",
                    node_type="Schema",
                    name=schema,
                    qualified_name=schema,
                    origin="detected",
                    detected_at=observed_at,
                )
            )
        for item in items:
            node_id = f"sql:{item.kind}:{item.schema_name}.{item.name}"
            nodes.append(
                GraphNode(
                    id=node_id,
                    node_type="Table" if item.kind == "table" else "View",
                    name=item.name,
                    qualified_name=f"{item.schema_name}.{item.name}",
                    origin="detected",
                    detected_at=observed_at,
                    updated_at=item.catalog_modified_at,
                    metadata={
                        "schema": item.schema_name,
                        "subdomain": item.subdomain,
                    },
                )
            )
            raw_edge_id = f"sql:schema:{item.schema_name}|{node_id}|CONTAINS"
            edges.append(
                GraphEdge(
                    id=hashlib.sha256(raw_edge_id.encode()).hexdigest(),
                    source_id=f"sql:schema:{item.schema_name}",
                    target_id=node_id,
                    relation_type="CONTAINS",
                    evidence="SQL catalog",
                    method="sql_catalog",
                    origin="detected",
                    confidence=1.0,
                    detected_at=observed_at,
                )
            )
        self.upsert_nodes(nodes)
        self.upsert_edges(edges)

    def load_inventory(self, *, limit: int) -> list[SqlInventoryItem]:
        """Load latest local inventory marked as cache."""
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT schema_name, object_name, kind, observed_at,
                       catalog_created_at, catalog_modified_at, column_count,
                       temporal_column_count, subdomain, subdomain_origin,
                       exact_row_count, freshness_column, data_freshness_at,
                       metrics_measured_at, upstream_count, downstream_count,
                       hygiene_signals_json
                FROM table_inventory
                ORDER BY schema_name, object_name
                LIMIT ?
                """,
                [limit],
            ).fetchall()
        return [
            SqlInventoryItem(
                schema=row[0],
                name=row[1],
                kind=row[2],
                source_status="cache",
                observed_at=_utc(row[3]),
                catalog_created_at=_utc(row[4]),
                catalog_modified_at=_utc(row[5]),
                column_count=row[6],
                temporal_column_count=row[7],
                subdomain=row[8],
                subdomain_origin=row[9],
                exact_row_count=row[10],
                freshness_column=row[11],
                data_freshness_at=_utc(row[12]),
                metrics_measured_at=_utc(row[13]),
                upstream_count=row[14],
                downstream_count=row[15],
                hygiene_signals=json.loads(row[16]),
            )
            for row in rows
        ]

    def save_table_audit(self, audit: SqlTableAuditData) -> None:
        """Update latest aggregate metrics without retaining rows."""
        item_id = _inventory_id(audit.object.schema_name, audit.object.name)
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE table_inventory
                SET exact_row_count = ?, freshness_column = ?,
                    data_freshness_at = ?, metrics_measured_at = ?,
                    hygiene_signals_json = ?
                WHERE id = ?
                """,
                [
                    audit.exact_row_count,
                    audit.freshness_column,
                    audit.data_freshness_at,
                    audit.measured_at,
                    json.dumps(audit.hygiene_signals),
                    item_id,
                ],
            )

    def mark_lineage_scanned(self, observed_at: datetime) -> None:
        """Mark that absence of lineage is now an observed result."""
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO graph_state VALUES ('lineage_scanned', ?)",
                [observed_at],
            )

    def lineage_scanned(self) -> bool:
        """Return whether at least one explicit lineage scan completed."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT count(*) FROM graph_state WHERE state_key = 'lineage_scanned'"
            ).fetchone()
        return bool(row and row[0])

    def upsert_nodes(self, nodes: list[GraphNode]) -> None:
        """Idempotently persist graph nodes."""
        with self._connect() as connection:
            for node in nodes:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO graph_nodes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        node.id,
                        node.node_type,
                        node.name,
                        node.qualified_name,
                        node.workspace_id,
                        node.origin,
                        node.detected_at,
                        node.updated_at,
                        json.dumps(node.metadata, ensure_ascii=False),
                    ],
                )

    def upsert_edges(self, edges: list[GraphEdge]) -> None:
        """Idempotently persist graph edges."""
        with self._connect() as connection:
            for edge in edges:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO graph_edges VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        edge.id,
                        edge.source_id,
                        edge.target_id,
                        edge.relation_type,
                        edge.evidence,
                        edge.method,
                        edge.origin,
                        edge.confidence,
                        edge.detected_at,
                        json.dumps(edge.metadata, ensure_ascii=False),
                    ],
                )

    def search_nodes(
        self,
        search: str,
        *,
        node_type: str | None,
        limit: int,
    ) -> list[GraphNode]:
        """Search nodes by name without exposing unrelated metadata."""
        clauses = ["lower(COALESCE(qualified_name, name)) LIKE ?"]
        params: list[Any] = [f"%{search.casefold()}%"]
        if node_type:
            clauses.append("node_type = ?")
            params.append(node_type)
        params.append(limit)
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM graph_nodes
                WHERE {" AND ".join(clauses)}
                ORDER BY node_type, name
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [_node(row) for row in rows]

    def neighborhood(
        self,
        node_id: str,
        *,
        direction: str,
        depth: int,
        limit: int,
    ) -> GraphNeighborhood:
        """Return a cycle-safe bounded neighborhood."""
        seen = {node_id}
        queue: deque[tuple[str, int]] = deque([(node_id, 0)])
        selected_edges: dict[str, GraphEdge] = {}
        while queue and len(seen) < limit:
            current, level = queue.popleft()
            if level >= depth:
                continue
            edges = self._edges_for(current, direction=direction)
            for edge in edges:
                selected_edges[edge.id] = edge
                candidates = (
                    [edge.source_id]
                    if direction == "upstream"
                    else [edge.target_id]
                    if direction == "downstream"
                    else [edge.source_id, edge.target_id]
                )
                for candidate in candidates:
                    if candidate not in seen and len(seen) < limit:
                        seen.add(candidate)
                        queue.append((candidate, level + 1))
        nodes = self._nodes_by_ids(seen)
        if not any(node.id == node_id for node in nodes):
            raise ResourceNotFoundError("Graph node was not found in the local cache")
        return GraphNeighborhood(
            center_id=node_id,
            nodes=nodes,
            edges=list(selected_edges.values()),
            truncated=bool(queue),
        )

    def counts_for_table(self, schema: str, name: str) -> tuple[int, int]:
        """Return structural lineage degree for one table."""
        node_id = f"sql:table:{schema}.{name}"
        with self._connect() as connection:
            upstream_row = connection.execute(
                """
                SELECT count(*) FROM graph_edges
                WHERE target_id = ? AND relation_type NOT IN ('CONTAINS', 'HAS_SCHEMA')
                """,
                [node_id],
            ).fetchone()
            downstream_row = connection.execute(
                """
                SELECT count(*) FROM graph_edges
                WHERE source_id = ? AND relation_type NOT IN ('CONTAINS', 'HAS_SCHEMA')
                """,
                [node_id],
            ).fetchone()
        upstream = upstream_row[0] if upstream_row else 0
        downstream = downstream_row[0] if downstream_row else 0
        return int(upstream), int(downstream)

    def _edges_for(self, node_id: str, *, direction: str) -> list[GraphEdge]:
        if direction == "upstream":
            where = "target_id = ?"
        elif direction == "downstream":
            where = "source_id = ?"
        else:
            where = "(source_id = ? OR target_id = ?)"
        params = [node_id] if direction != "both" else [node_id, node_id]
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM graph_edges WHERE {where}",
                params,
            ).fetchall()
        return [_edge(row) for row in rows]

    def _nodes_by_ids(self, ids: set[str]) -> list[GraphNode]:
        if not ids:
            return []
        placeholders = ", ".join("?" for _ in ids)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM graph_nodes WHERE id IN ({placeholders})",
                list(ids),
            ).fetchall()
        return [_node(row) for row in rows]


def _inventory_id(schema: str, name: str) -> str:
    return f"sql:table:{schema}.{name}"


def _utc(value: Any) -> datetime | None:
    if value is None:
        return None
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _node(row: tuple[Any, ...]) -> GraphNode:
    detected_at = _utc(row[6])
    if detected_at is None:
        raise ValueError("Graph node is missing detected_at")
    return GraphNode(
        id=row[0],
        node_type=row[1],
        name=row[2],
        qualified_name=row[3],
        workspace_id=row[4],
        origin=row[5],
        detected_at=detected_at,
        updated_at=_utc(row[7]),
        metadata=json.loads(row[8]),
    )


def _edge(row: tuple[Any, ...]) -> GraphEdge:
    detected_at = _utc(row[8])
    if detected_at is None:
        raise ValueError("Graph edge is missing detected_at")
    return GraphEdge(
        id=row[0],
        source_id=row[1],
        target_id=row[2],
        relation_type=row[3],
        evidence=row[4],
        method=row[5],
        origin=row[6],
        confidence=row[7],
        detected_at=detected_at,
        metadata=json.loads(row[9]),
    )
