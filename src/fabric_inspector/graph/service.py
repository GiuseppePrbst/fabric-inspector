"""Technical lineage graph service backed by DuckDB."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import PurePath

from sqlglot import exp, parse
from sqlglot.errors import ParseError

from fabric_inspector.errors import FabricInspectorError
from fabric_inspector.graph.repository import GraphRepository
from fabric_inspector.models import (
    GraphEdge,
    GraphExportData,
    GraphExportInput,
    GraphNeighborhood,
    GraphNode,
    GraphQueryInput,
    GraphScanData,
    GraphScanInput,
    GraphSearchInput,
    OneLakeListInput,
    OneLakeReadTextInput,
)
from fabric_inspector.services.fabric import FabricService
from fabric_inspector.services.onelake import OneLakeService
from fabric_inspector.settings import Settings


class GraphService:
    """Build and query a bounded graph without persisting corporate rows."""

    def __init__(
        self,
        repository: GraphRepository,
        fabric: FabricService,
        settings: Settings,
        onelake: OneLakeService,
    ) -> None:
        self._repository = repository
        self._fabric = fabric
        self._onelake = onelake
        if settings.sources_linked:
            self._seed_declared_source_link(settings)

    def _seed_declared_source_link(self, settings: Settings) -> None:
        """Persist a declared association without asserting environment equality."""
        detected_at = datetime.now(tz=UTC)
        sql_id = "source:sql:configured"
        onelake_id = "source:onelake:configured"
        self._repository.upsert_nodes(
            [
                GraphNode(
                    id=sql_id,
                    node_type="SQLEndpoint",
                    name=f"SQL {settings.sql_environment_label}",
                    origin="declared",
                    detected_at=detected_at,
                ),
                GraphNode(
                    id=onelake_id,
                    node_type="ExternalSource",
                    name=f"OneLake {settings.onelake_environment_label}",
                    origin="declared",
                    detected_at=detected_at,
                ),
            ]
        )
        self._repository.upsert_edges(
            [
                _edge(
                    sql_id,
                    onelake_id,
                    "REFERENCES",
                    "user_configuration",
                    "declared",
                    detected_at,
                    metadata={"equivalence_confirmed": False},
                )
            ]
        )

    def scan_workspace(self, request: GraphScanInput) -> GraphScanData:
        """Explicitly scan read-only Fabric items and official beta relations."""
        workspace = self._fabric.resolve_workspace(request.workspace_name)
        item_result = self._fabric.list_items(
            request.model_copy(update={"workspace_name": workspace.display_name})
        )
        items = item_result.items[: request.max_items]
        scanned_at = datetime.now(tz=UTC)
        workspace_node = GraphNode(
            id=f"fabric:workspace:{workspace.id}",
            node_type="Workspace",
            name=workspace.display_name,
            qualified_name=workspace.display_name,
            workspace_id=workspace.id,
            origin="official",
            detected_at=scanned_at,
        )
        nodes = [workspace_node]
        edges: list[GraphEdge] = []
        known_ids = {item.id for item in items}
        for item in items:
            item_node_id = f"fabric:item:{item.id}"
            nodes.append(
                GraphNode(
                    id=item_node_id,
                    node_type=item.item_type,
                    name=item.display_name,
                    qualified_name=item.display_name,
                    workspace_id=workspace.id,
                    origin="official",
                    detected_at=scanned_at,
                    metadata={"folder_id": item.folder_id},
                )
            )
            edges.append(
                _edge(
                    workspace_node.id,
                    item_node_id,
                    "CONTAINS",
                    "fabric_core_items",
                    "official",
                    scanned_at,
                )
            )
            if not request.include_relations or item.item_type == "Folder":
                continue
            for direction in ("upstream", "downstream"):
                for relation in self._fabric.relations(
                    workspace.id,
                    item.id,
                    direction=direction,
                ):
                    source, target = _relation_ids(relation, item.id, direction)
                    if not source or not target:
                        continue
                    if source not in known_ids:
                        nodes.append(_external_item_node(source, workspace.id, scanned_at))
                    if target not in known_ids:
                        nodes.append(_external_item_node(target, workspace.id, scanned_at))
                    edges.append(
                        _edge(
                            f"fabric:item:{source}",
                            f"fabric:item:{target}",
                            "DEPENDS_ON",
                            "fabric_beta_relations",
                            "official",
                            scanned_at,
                            metadata={"beta": True},
                        )
                    )
        self._repository.upsert_nodes(nodes)
        self._repository.upsert_edges(edges)
        local_nodes, local_edges = self._scan_local_sql(scanned_at)
        self._repository.mark_lineage_scanned(scanned_at)
        return GraphScanData(
            workspace=workspace,
            node_count=len({node.id for node in nodes}) + local_nodes,
            edge_count=len({edge.id for edge in edges}) + local_edges,
            scanned_at=scanned_at,
        )

    def _scan_local_sql(self, scanned_at: datetime) -> tuple[int, int]:
        """Detect bounded table references in locally available SQL files."""
        try:
            listing = self._onelake.list_entries(
                OneLakeListInput(
                    recursive=True,
                    max_depth=3,
                    max_results=200,
                    extensions=[".sql"],
                )
            )
        except FabricInspectorError:
            return 0, 0
        nodes: dict[str, GraphNode] = {}
        edges: dict[str, GraphEdge] = {}
        for entry in listing.entries:
            if entry.kind != "file" or entry.availability != "local":
                continue
            try:
                content = self._onelake.read_text(
                    OneLakeReadTextInput(path=entry.path, max_bytes=262_144)
                ).content
                statements = parse(content, read="tsql")
            except (FabricInspectorError, ParseError):
                continue
            file_id = f"onelake:file:{hashlib.sha256(entry.path.encode()).hexdigest()}"
            nodes[file_id] = GraphNode(
                id=file_id,
                node_type="File",
                name=PurePath(entry.path).name,
                qualified_name=entry.path,
                origin="detected",
                detected_at=scanned_at,
                updated_at=entry.modified_at,
                metadata={"availability": "local", "extension": ".sql"},
            )
            for statement in statements:
                if statement is None:
                    continue
                for table in statement.find_all(exp.Table):
                    if table.catalog or not table.name:
                        continue
                    schema = table.db or "unknown"
                    table_id = f"sql:table:{schema}.{table.name}"
                    nodes[table_id] = GraphNode(
                        id=table_id,
                        node_type="Table",
                        name=table.name,
                        qualified_name=f"{schema}.{table.name}",
                        origin="detected",
                        detected_at=scanned_at,
                    )
                    edge = _edge(
                        table_id,
                        file_id,
                        "REFERENCES",
                        "local_sql_ast",
                        "detected",
                        scanned_at,
                    )
                    edges[edge.id] = edge
        self._repository.upsert_nodes(list(nodes.values()))
        self._repository.upsert_edges(list(edges.values()))
        return len(nodes), len(edges)

    def search(self, request: GraphSearchInput) -> list[GraphNode]:
        """Search cached technical graph nodes."""
        return self._repository.search_nodes(
            request.search,
            node_type=request.node_type,
            limit=request.limit,
        )

    def upstream(self, request: GraphQueryInput) -> GraphNeighborhood:
        """Return bounded upstream dependencies."""
        return self._repository.neighborhood(
            request.node_id,
            direction="upstream",
            depth=request.depth,
            limit=request.limit,
        )

    def downstream(self, request: GraphQueryInput) -> GraphNeighborhood:
        """Return bounded downstream dependents."""
        return self._repository.neighborhood(
            request.node_id,
            direction="downstream",
            depth=request.depth,
            limit=request.limit,
        )

    def impact(self, request: GraphQueryInput) -> GraphNeighborhood:
        """Return bounded bidirectional impact context."""
        return self._repository.neighborhood(
            request.node_id,
            direction="both",
            depth=request.depth,
            limit=request.limit,
        )

    def export(self, request: GraphExportInput) -> GraphExportData:
        """Export bounded impact context as JSON or Mermaid."""
        graph = self.impact(request)
        if request.format == "json":
            content = json.dumps(graph.model_dump(mode="json"), ensure_ascii=False, indent=2)
        else:
            lines = ["flowchart LR"]
            for node in graph.nodes:
                label = node.qualified_name or node.name
                lines.append(f'  {_mermaid_id(node.id)}["{_escape(label)}"]')
            for edge in graph.edges:
                lines.append(
                    f"  {_mermaid_id(edge.source_id)} -->|{_escape(edge.relation_type)}| "
                    f"{_mermaid_id(edge.target_id)}"
                )
            content = "\n".join(lines)
        return GraphExportData(format=request.format, content=content)


def _edge(
    source: str,
    target: str,
    relation_type: str,
    method: str,
    origin: str,
    detected_at: datetime,
    *,
    metadata: dict[str, object] | None = None,
) -> GraphEdge:
    identifier = hashlib.sha256(f"{source}|{target}|{relation_type}|{origin}".encode()).hexdigest()
    return GraphEdge(
        id=identifier,
        source_id=source,
        target_id=target,
        relation_type=relation_type,
        evidence=method,
        method=method,
        origin=origin,  # type: ignore[arg-type]
        confidence=1.0,
        detected_at=detected_at,
        metadata=metadata or {},
    )


def _relation_ids(
    relation: dict[str, object],
    item_id: str,
    direction: str,
) -> tuple[str | None, str | None]:
    source = _relation_item_id(relation, "sourceItemId", "sourceItem")
    target = _relation_item_id(relation, "targetItemId", "targetItem")
    if source and target:
        return source, target
    related = _relation_item_id(relation, "relatedItemId", "relatedItem")
    return (related, item_id) if direction == "upstream" else (item_id, related)


def _relation_item_id(
    relation: dict[str, object],
    direct_key: str,
    object_key: str,
) -> str | None:
    direct = relation.get(direct_key)
    if direct:
        return str(direct)
    nested = relation.get(object_key)
    if isinstance(nested, dict) and nested.get("id"):
        return str(nested["id"])
    return None


def _external_item_node(item_id: str, workspace_id: str, when: datetime) -> GraphNode:
    return GraphNode(
        id=f"fabric:item:{item_id}",
        node_type="FabricItem",
        name="Elemento relacionado",
        workspace_id=workspace_id,
        origin="official",
        detected_at=when,
        metadata={"partial": True, "beta": True},
    )


def _mermaid_id(value: str) -> str:
    return "n" + hashlib.sha256(value.encode()).hexdigest()[:12]


def _escape(value: str) -> str:
    return value.replace('"', "'").replace("|", "/")
