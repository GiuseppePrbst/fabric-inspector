"""Transport-neutral services for read-only Fabric SQL inspection."""

import hashlib
import re
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Any, Protocol
from uuid import uuid4

from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from fabric_inspector.adapters.fabric_sql import RawSqlResult, quote_identifier
from fabric_inspector.errors import ConfigurationError, SqlExecutionError
from fabric_inspector.graph.repository import GraphRepository
from fabric_inspector.models import (
    GraphEdge,
    GraphNode,
    SqlCatalogData,
    SqlCatalogInput,
    SqlHealthData,
    SqlInventoryItem,
    SqlObjectDescriptionData,
    SqlObjectInput,
    SqlProfileData,
    SqlProfileInput,
    SqlQueryInput,
    SqlQueryResult,
    SqlSampleInput,
    SqlTableAuditData,
    SqlTableAuditInput,
    SqlValidationData,
)
from fabric_inspector.security.sql_audit import SqlAuditEvent, SqlAuditWriter
from fabric_inspector.security.sql_guard import SqlGuard, ValidatedSql
from fabric_inspector.settings import Settings

_SENSITIVE_TERMS = frozenset(
    {
        "address",
        "clientsecret",
        "connectionstring",
        "correo",
        "credential",
        "direccion",
        "dni",
        "email",
        "key",
        "mail",
        "password",
        "phone",
        "pwd",
        "rut",
        "sas",
        "secret",
        "telefono",
        "token",
    }
)


class SqlAdapter(Protocol):
    """Adapter contract used by MCP and HTTP through the SQL service."""

    def health(self) -> SqlHealthData: ...

    def list_schemas(self, *, limit: int) -> list[str]: ...

    def list_objects(
        self,
        *,
        kind: str | None,
        schema: str | None,
        search: str | None,
        limit: int,
    ) -> tuple[list[SqlInventoryItem], bool]: ...

    def describe_object(self, *, schema: str, name: str) -> SqlObjectDescriptionData: ...

    def execute(
        self,
        sql: str,
        *,
        params: tuple[Any, ...] = (),
        max_rows: int,
        max_bytes: int | None = None,
    ) -> RawSqlResult: ...


class SqlService:
    """Apply SQL policy before delegating to the Fabric adapter."""

    def __init__(
        self,
        settings: Settings,
        adapter: SqlAdapter,
        guard: SqlGuard,
        audit: SqlAuditWriter,
        repository: GraphRepository,
    ) -> None:
        self._settings = settings
        self._adapter = adapter
        self._guard = guard
        self._audit = audit
        self._repository = repository

    def health(self) -> SqlHealthData:
        """Perform a manually requested live SQL health check."""
        return self._adapter.health()

    def catalog(
        self,
        request: SqlCatalogInput,
        *,
        kind: str | None = None,
    ) -> SqlCatalogData:
        """List bounded schemas and SQL objects."""
        limit = min(request.limit, 1000)
        if request.source == "cache":
            objects = self._repository.load_inventory(limit=1001)
            if request.schema_name:
                objects = [item for item in objects if item.schema_name == request.schema_name]
            if request.search:
                search = request.search.casefold()
                objects = [
                    item
                    for item in objects
                    if search in f"{item.schema_name}.{item.name}".casefold()
                ]
            truncated = len(objects) > limit
            objects = objects[:limit]
            observations = [item.observed_at for item in objects if item.observed_at]
            observed_at = max(observations, default=None)
            return SqlCatalogData(
                schemas=sorted({item.schema_name for item in objects}),
                objects=objects,
                truncated=truncated,
                source_status="cache" if objects else "unknown",
                observed_at=observed_at,
            )

        schemas = self._adapter.list_schemas(limit=limit)
        objects, truncated = self._adapter.list_objects(
            kind=kind,
            schema=request.schema_name,
            search=request.search,
            limit=limit,
        )
        observed_at = datetime.now(tz=UTC)
        if kind is None and request.schema_name is None and request.search is None:
            self._scan_view_lineage(objects, observed_at)
        cached_metrics = {
            (item.schema_name, item.name): item
            for item in self._repository.load_inventory(limit=1000)
        }
        inventory = [
            self._enrich_inventory(
                _merge_cached_metrics(
                    item,
                    cached_metrics.get((item.schema_name, item.name)),
                ),
                observed_at,
            )
            for item in objects
        ]
        if kind is None and request.schema_name is None and request.search is None:
            self._repository.save_inventory(inventory, observed_at)
        return SqlCatalogData(
            schemas=schemas,
            objects=inventory,
            truncated=truncated,
            source_status="live",
            observed_at=observed_at,
        )

    def describe(self, request: SqlObjectInput) -> SqlObjectDescriptionData:
        """Describe a visible table or view."""
        description = self._adapter.describe_object(
            schema=request.schema_name,
            name=request.name,
        )
        return description.model_copy(
            update={
                "columns": [
                    column.model_copy(update={"sensitive": _is_sensitive(column.name)})
                    for column in description.columns
                ]
            }
        )

    def sample(self, request: SqlSampleInput) -> SqlQueryResult:
        """Return a bounded sample with sensitive columns excluded by default."""
        description = self.describe(
            SqlObjectInput(
                connection=request.connection,
                schema=request.schema_name,
                name=request.name,
            )
        )
        include_sensitive = self._allow_sensitive(request.include_sensitive)
        selected = [
            column for column in description.columns if include_sensitive or not column.sensitive
        ]
        if not selected:
            raise SqlExecutionError("No non-sensitive columns are available for sampling")
        column_sql = ", ".join(quote_identifier(column.name) for column in selected)
        query = (
            f"SELECT TOP {min(request.max_rows, self._settings.sql_max_rows)} {column_sql} "
            f"FROM {quote_identifier(request.schema_name)}.{quote_identifier(request.name)}"
        )
        return self._execute_validated(
            SqlQueryInput(
                query=query,
                max_rows=request.max_rows,
                include_sensitive=include_sensitive,
            ),
            operation="sample",
        )

    def profile(self, request: SqlProfileInput) -> SqlProfileData:
        """Compute bounded sample statistics and optional exact count."""
        sample = self.sample(
            SqlSampleInput(
                connection=request.connection,
                schema=request.schema_name,
                name=request.name,
                max_rows=min(request.sample_rows, self._settings.sql_max_rows),
            )
        )
        null_counts: dict[str, int] = {}
        distinct_values: dict[str, set[str]] = {}
        for index, column in enumerate(sample.columns):
            null_counts[column] = sum(row[index] is None for row in sample.rows)
            distinct_values[column] = {
                repr(row[index]) for row in sample.rows if row[index] is not None
            }
        exact_row_count: int | None = None
        if request.exact_count:
            count_result = self._execute_validated(
                SqlQueryInput(
                    query=(
                        "SELECT COUNT_BIG(*) AS row_count FROM "
                        f"{quote_identifier(request.schema_name)}.{quote_identifier(request.name)}"
                    ),
                    max_rows=1,
                ),
                operation="exact_count",
            )
            if count_result.rows:
                exact_row_count = int(count_result.rows[0][0])
        description = self.describe(
            SqlObjectInput(
                connection=request.connection,
                schema=request.schema_name,
                name=request.name,
            )
        )
        return SqlProfileData(
            object=description.object,
            sample_rows=sample.row_count,
            exact_row_count=exact_row_count,
            null_counts=null_counts,
            distinct_counts={name: len(values) for name, values in distinct_values.items()},
        )

    def audit_table(self, request: SqlTableAuditInput) -> SqlTableAuditData:
        """Measure exact row count and optional freshness for one selected table."""
        description = self.describe(
            SqlObjectInput(
                connection=request.connection,
                schema=request.schema_name,
                name=request.name,
            )
        )
        if description.object.kind != "table":
            raise SqlExecutionError("Only tables can be audited")
        freshness_column = None
        if request.freshness_column:
            column = next(
                (item for item in description.columns if item.name == request.freshness_column),
                None,
            )
            if column is None:
                raise SqlExecutionError("Freshness column was not found")
            if column.data_type.casefold() not in {
                "date",
                "datetime",
                "datetime2",
                "datetimeoffset",
                "smalldatetime",
            }:
                raise SqlExecutionError("Freshness column must use a temporal SQL type")
            freshness_column = column.name

        qualified = f"{quote_identifier(request.schema_name)}.{quote_identifier(request.name)}"
        count_result = self._execute_validated(
            SqlQueryInput(
                query=f"SELECT COUNT_BIG(*) AS row_count FROM {qualified}",
                max_rows=1,
            ),
            operation="table_audit_count",
        )
        exact_row_count = int(count_result.rows[0][0])
        data_freshness_at = None
        if freshness_column:
            freshness_result = self._execute_validated(
                SqlQueryInput(
                    query=(
                        f"SELECT MAX({quote_identifier(freshness_column)}) AS latest_value "
                        f"FROM {qualified}"
                    ),
                    max_rows=1,
                ),
                operation="table_audit_freshness",
            )
            if freshness_result.rows and freshness_result.rows[0][0] is not None:
                data_freshness_at = _as_datetime(freshness_result.rows[0][0])
        measured_at = datetime.now(tz=UTC)
        cached = next(
            (
                item
                for item in self._repository.load_inventory(limit=1000)
                if item.schema_name == request.schema_name and item.name == request.name
            ),
            None,
        )
        signals = _hygiene_signals(
            request.schema_name,
            request.name,
            data_freshness_at=data_freshness_at,
            temporal_column_count=sum(
                column.data_type.casefold()
                in {"date", "datetime", "datetime2", "datetimeoffset", "smalldatetime"}
                for column in description.columns
            ),
            exact_row_count=exact_row_count,
            upstream_count=cached.upstream_count if cached else 0,
            downstream_count=cached.downstream_count if cached else 0,
            lineage_known=self._repository.lineage_scanned(),
        )
        result = SqlTableAuditData(
            object=description.object,
            exact_row_count=exact_row_count,
            freshness_column=freshness_column,
            data_freshness_at=data_freshness_at,
            measured_at=measured_at,
            hygiene_signals=signals,
        )
        self._repository.save_table_audit(result)
        return result

    def validate(self, request: SqlQueryInput) -> SqlValidationData:
        """Validate and normalize a read-only SQL query without connecting."""
        validated = self._guard.validate(
            request.query,
            requested_max_rows=request.max_rows,
        )
        return _validation_data(validated)

    def query(self, request: SqlQueryInput) -> SqlQueryResult:
        """Validate and execute one bounded read-only query."""
        if request.preview:
            validation = self.validate(request)
            return SqlQueryResult(
                columns=[],
                rows=[],
                row_count=0,
                truncated=False,
                elapsed_ms=0,
                response_bytes=0,
                query_fingerprint=_fingerprint(validation.normalized_query),
                preview=validation,
            )
        return self._execute_validated(request, operation="query")

    def _execute_validated(
        self,
        request: SqlQueryInput,
        *,
        operation: str,
    ) -> SqlQueryResult:
        validated = self._guard.validate(
            request.query,
            requested_max_rows=request.max_rows,
        )
        query_fingerprint = _fingerprint(validated.normalized_query)
        correlation_id = str(uuid4())
        started = perf_counter()
        row_count = 0
        truncated = False
        try:
            raw = self._adapter.execute(
                validated.normalized_query,
                max_rows=validated.max_rows or self._settings.sql_max_rows,
                max_bytes=self._settings.sql_max_response_bytes,
            )
            columns, rows, omitted = self._filter_sensitive(
                raw.columns,
                raw.rows,
                include_sensitive=request.include_sensitive,
            )
            row_count = len(rows)
            truncated = raw.truncated
            result = SqlQueryResult(
                columns=columns,
                rows=rows,
                row_count=row_count,
                truncated=truncated,
                elapsed_ms=raw.elapsed_ms,
                response_bytes=raw.response_bytes,
                omitted_columns=omitted,
                query_fingerprint=query_fingerprint,
            )
        except Exception:
            self._audit.append(
                SqlAuditEvent(
                    correlation_id=correlation_id,
                    query_fingerprint=query_fingerprint,
                    operation=operation,
                    outcome="error",
                    duration_ms=round((perf_counter() - started) * 1000, 2),
                    row_count=0,
                    truncated=False,
                )
            )
            raise
        self._audit.append(
            SqlAuditEvent(
                correlation_id=correlation_id,
                query_fingerprint=query_fingerprint,
                operation=operation,
                outcome="ok",
                duration_ms=round((perf_counter() - started) * 1000, 2),
                row_count=row_count,
                truncated=truncated,
            )
        )
        return result

    def _filter_sensitive(
        self,
        columns: list[str],
        rows: list[list[object]],
        *,
        include_sensitive: bool,
    ) -> tuple[list[str], list[list[object]], list[str]]:
        if self._allow_sensitive(include_sensitive):
            return columns, rows, []
        kept_indexes = [index for index, name in enumerate(columns) if not _is_sensitive(name)]
        omitted = [name for index, name in enumerate(columns) if index not in kept_indexes]
        return (
            [columns[index] for index in kept_indexes],
            [[row[index] for index in kept_indexes] for row in rows],
            omitted,
        )

    def _allow_sensitive(self, requested: bool) -> bool:
        if requested and not self._settings.sql_allow_sensitive_output:
            raise ConfigurationError("Sensitive SQL output is disabled by configuration")
        return requested and self._settings.sql_allow_sensitive_output

    def _enrich_inventory(
        self,
        item: SqlInventoryItem,
        observed_at: datetime,
    ) -> SqlInventoryItem:
        upstream_count, downstream_count = self._repository.counts_for_table(
            item.schema_name,
            item.name,
        )
        subdomain = _infer_subdomain(item.name)
        return item.model_copy(
            update={
                "source_status": "live",
                "observed_at": observed_at,
                "subdomain": subdomain,
                "subdomain_origin": "inferred" if subdomain else None,
                "upstream_count": upstream_count,
                "downstream_count": downstream_count,
                "hygiene_signals": _hygiene_signals(
                    item.schema_name,
                    item.name,
                    data_freshness_at=item.data_freshness_at,
                    temporal_column_count=item.temporal_column_count,
                    exact_row_count=item.exact_row_count,
                    upstream_count=upstream_count,
                    downstream_count=downstream_count,
                    lineage_known=self._repository.lineage_scanned(),
                ),
            }
        )

    def _scan_view_lineage(
        self,
        items: list[SqlInventoryItem],
        observed_at: datetime,
    ) -> None:
        """Detect view dependencies without persisting definitions."""
        nodes: list[GraphNode] = []
        edges: list[GraphEdge] = []
        for item in items:
            if item.kind != "view":
                continue
            description = self._adapter.describe_object(
                schema=item.schema_name,
                name=item.name,
            )
            if not description.view_definition:
                continue
            try:
                tree = parse_one(description.view_definition, read="tsql")
            except ParseError:
                continue
            target_id = f"sql:view:{item.schema_name}.{item.name}"
            for table in tree.find_all(exp.Table):
                if table.catalog:
                    continue
                source_schema = table.db or item.schema_name
                source_name = table.name
                if not source_name:
                    continue
                source_id = f"sql:table:{source_schema}.{source_name}"
                nodes.append(
                    GraphNode(
                        id=source_id,
                        node_type="Table",
                        name=source_name,
                        qualified_name=f"{source_schema}.{source_name}",
                        origin="detected",
                        detected_at=observed_at,
                    )
                )
                raw_id = f"{source_id}|{target_id}|DERIVED_FROM|view_definition"
                edges.append(
                    GraphEdge(
                        id=hashlib.sha256(raw_id.encode()).hexdigest(),
                        source_id=source_id,
                        target_id=target_id,
                        relation_type="DERIVED_FROM",
                        evidence="Authorized SQL view definition",
                        method="sql_ast",
                        origin="detected",
                        confidence=1.0,
                        detected_at=observed_at,
                    )
                )
        self._repository.upsert_nodes(nodes)
        self._repository.upsert_edges(edges)


def _is_sensitive(name: str) -> bool:
    normalized = "".join(character for character in name.casefold() if character.isalnum())
    return any(term in normalized for term in _SENSITIVE_TERMS)


def _fingerprint(query: str) -> str:
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


def _validation_data(validated: ValidatedSql) -> SqlValidationData:
    return SqlValidationData(
        allowed=True,
        statement_type=validated.statement_type,
        normalized_query=validated.normalized_query,
        max_rows=validated.max_rows,
        referenced_object_count=validated.referenced_object_count,
        warnings=list(validated.warnings),
    )


_OBJECT_PREFIXES = frozenset({"tb", "vw", "fct", "dim", "stg", "tmp"})
_SUSPICIOUS_TERMS = frozenset(
    {
        "tmp",
        "temp",
        "prueba",
        "test",
        "copy",
        "copia",
        "bak",
        "backup",
        "old",
        "legacy",
        "borrador",
        "sandbox",
    }
)


def _infer_subdomain(name: str) -> str | None:
    parts = [part for part in re.split(r"[^a-z0-9]+", name.casefold()) if part]
    while parts and parts[0] in _OBJECT_PREFIXES:
        parts.pop(0)
    return parts[0] if parts else None


def _hygiene_signals(
    schema: str,
    name: str,
    *,
    data_freshness_at: datetime | None,
    temporal_column_count: int,
    exact_row_count: int | None,
    upstream_count: int,
    downstream_count: int,
    lineage_known: bool,
) -> list[str]:
    normalized = set(re.split(r"[^a-z0-9]+", name.casefold()))
    signals: list[str] = []
    del temporal_column_count
    if normalized & _SUSPICIOUS_TERMS:
        signals.append("prueba" if normalized & {"prueba", "test"} else "temporal")
    if normalized & {"backup", "bak", "copy", "copia"}:
        signals.append("backup")
    if re.search(r"(?:^|_)v\d+(?:_|$)", name.casefold()):
        signals.append("versionada")
    if exact_row_count == 0:
        signals.append("vacia")
    if schema.casefold() == "dev":
        signals.append("dev")
    if data_freshness_at:
        freshness = data_freshness_at
        if freshness.tzinfo is None:
            freshness = freshness.replace(tzinfo=UTC)
        if datetime.now(tz=UTC) - freshness > timedelta(days=90):
            signals.append("stale")
    if lineage_known and upstream_count == 0 and downstream_count == 0:
        signals.append("sin_linaje")
    return list(dict.fromkeys(signals))


def _as_datetime(value: object) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _merge_cached_metrics(
    current: SqlInventoryItem,
    cached: SqlInventoryItem | None,
) -> SqlInventoryItem:
    if cached is None:
        return current
    return current.model_copy(
        update={
            "exact_row_count": cached.exact_row_count,
            "freshness_column": cached.freshness_column,
            "data_freshness_at": cached.data_freshness_at,
            "metrics_measured_at": cached.metrics_measured_at,
        }
    )
