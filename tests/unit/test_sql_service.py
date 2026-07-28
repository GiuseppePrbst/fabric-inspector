"""SQL service tests with synthetic data only."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import pytest

from fabric_inspector.adapters.fabric_sql import RawSqlResult
from fabric_inspector.errors import ConfigurationError
from fabric_inspector.graph.repository import GraphRepository
from fabric_inspector.models import (
    SqlCatalogInput,
    SqlColumn,
    SqlHealthData,
    SqlInventoryItem,
    SqlObjectDescriptionData,
    SqlObjectInput,
    SqlObjectSummary,
    SqlQueryInput,
    SqlSampleInput,
    SqlTableAuditInput,
)
from fabric_inspector.security.sql_audit import SqlAuditWriter
from fabric_inspector.security.sql_guard import SqlGuard
from fabric_inspector.services.sql import SqlService
from fabric_inspector.settings import Settings


class FakeSqlAdapter:
    """Synthetic adapter that never opens a network connection."""

    def __init__(self) -> None:
        self.executed: list[str] = []

    def health(self) -> SqlHealthData:
        return SqlHealthData(
            status="available",
            connection_alias="Synthetic",
            authentication="Synthetic",
            checked_at=datetime.now(tz=UTC),
            latency_ms=1.0,
        )

    def list_schemas(self, *, limit: int) -> list[str]:
        return ["dbo"][:limit]

    def list_objects(
        self,
        *,
        kind: str | None,
        schema: str | None,
        search: str | None,
        limit: int,
    ) -> tuple[list[SqlInventoryItem], bool]:
        del schema, search
        object_kind: Literal["table", "view"] = "view" if kind == "view" else "table"
        return [SqlInventoryItem(schema="dbo", name="synthetic_table", kind=object_kind)][
            :limit
        ], False

    def describe_object(self, *, schema: str, name: str) -> SqlObjectDescriptionData:
        return SqlObjectDescriptionData(
            object=SqlObjectSummary(schema=schema, name=name, kind="table"),
            columns=[
                SqlColumn(
                    name="id",
                    data_type="int",
                    nullable=False,
                    ordinal=1,
                ),
                SqlColumn(
                    name="email_address",
                    data_type="varchar",
                    nullable=True,
                    ordinal=2,
                ),
                SqlColumn(
                    name="updated_at",
                    data_type="datetime2",
                    nullable=True,
                    ordinal=3,
                ),
            ],
        )

    def execute(
        self,
        sql: str,
        *,
        params: tuple[object, ...] = (),
        max_rows: int,
        max_bytes: int | None = None,
    ) -> RawSqlResult:
        del params, max_rows, max_bytes
        self.executed.append(sql)
        if "COUNT_BIG" in sql:
            return RawSqlResult(
                columns=["row_count"],
                rows=[[2]],
                truncated=False,
                elapsed_ms=1.0,
                response_bytes=3,
            )
        if "MAX(" in sql:
            return RawSqlResult(
                columns=["latest_value"],
                rows=[["2026-01-02T03:04:05+00:00"]],
                truncated=False,
                elapsed_ms=1.0,
                response_bytes=32,
            )
        return RawSqlResult(
            columns=["id", "email_address"],
            rows=[[1, "synthetic@example.invalid"], [2, None]],
            truncated=False,
            elapsed_ms=2.0,
            response_bytes=64,
        )


def make_service(tmp_path: Path) -> tuple[SqlService, FakeSqlAdapter, Path]:
    settings = Settings(
        environment="test",
        sql_server="synthetic-server",
        sql_database="synthetic-database",
        sql_auth_mode="interactive",
        sql_audit_path=tmp_path / "audit.jsonl",
    )
    adapter = FakeSqlAdapter()
    service = SqlService(
        settings,
        adapter,
        SqlGuard(
            max_rows=settings.sql_max_rows,
            max_query_characters=settings.sql_max_query_characters,
            max_referenced_objects=settings.sql_max_referenced_objects,
        ),
        SqlAuditWriter(settings.sql_audit_path),
        GraphRepository(tmp_path / "cache.duckdb"),
    )
    return service, adapter, settings.sql_audit_path


def test_catalog_and_description_are_transport_neutral(tmp_path: Path) -> None:
    service, _, _ = make_service(tmp_path)

    catalog = service.catalog(SqlCatalogInput(limit=10))
    description = service.describe(SqlObjectInput(schema="dbo", name="synthetic_table"))

    assert catalog.schemas == ["dbo"]
    assert catalog.objects[0].name == "synthetic_table"
    assert description.columns[1].sensitive is True


def test_query_filters_sensitive_columns_and_audits_no_raw_values(tmp_path: Path) -> None:
    service, adapter, audit_path = make_service(tmp_path)

    result = service.query(SqlQueryInput(query="SELECT id, email_address FROM dbo.synthetic_table"))

    assert result.columns == ["id"]
    assert result.rows == [[1], [2]]
    assert result.omitted_columns == ["email_address"]
    assert "TOP 1000" in adapter.executed[0]
    audit = audit_path.read_text(encoding="utf-8")
    assert "SELECT" not in audit
    assert "synthetic_table" not in audit
    assert "synthetic@example.invalid" not in audit


def test_sensitive_output_requires_explicit_configuration(tmp_path: Path) -> None:
    service, _, _ = make_service(tmp_path)

    with pytest.raises(ConfigurationError):
        service.query(
            SqlQueryInput(
                query="SELECT email_address FROM dbo.synthetic_table",
                include_sensitive=True,
            )
        )


def test_sample_is_bounded_and_uses_catalog_columns(tmp_path: Path) -> None:
    service, adapter, _ = make_service(tmp_path)

    result = service.sample(SqlSampleInput(schema="dbo", name="synthetic_table", max_rows=10))

    assert result.columns == ["id"]
    assert "email_address" not in adapter.executed[0]


def test_explicit_table_audit_persists_only_aggregate_metrics(tmp_path: Path) -> None:
    service, adapter, _ = make_service(tmp_path)
    service.catalog(SqlCatalogInput(limit=10))

    result = service.audit_table(
        SqlTableAuditInput(
            schema="dbo",
            name="synthetic_table",
            freshness_column="updated_at",
        )
    )

    assert result.exact_row_count == 2
    assert result.data_freshness_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert sum("COUNT_BIG" in query for query in adapter.executed) == 1
    assert sum("MAX(" in query for query in adapter.executed) == 1
