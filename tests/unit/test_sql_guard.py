"""Strict read-only SQL Guard tests."""

import pytest

from fabric_inspector.errors import SqlValidationError
from fabric_inspector.security.sql_guard import SqlGuard


@pytest.fixture
def guard() -> SqlGuard:
    return SqlGuard(
        max_rows=1000,
        max_query_characters=50_000,
        max_referenced_objects=20,
    )


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM dbo.table_name",
        "WITH x AS (SELECT 1 AS id) SELECT * FROM x",
        "SELECT TOP 10 * FROM dbo.table_name",
        " select\n*\nfrom dbo.table_name -- benign comment",
        "SELECT 'DROP TABLE dbo.x' AS harmless_text",
        "SELECT * FROM (SELECT TOP 2 * FROM dbo.table_name) AS x",
        "DESCRIBE dbo.table_name",
        "SHOW TABLES",
    ],
)
def test_allowed_queries_are_parsed_and_bounded(guard: SqlGuard, query: str) -> None:
    result = guard.validate(query)

    assert result.statement_type in {"SELECT", "DESCRIBE", "SHOW"}
    assert result.normalized_query
    if result.statement_type == "SELECT":
        assert result.max_rows is not None


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM dbo.table_name",
        "drop table dbo.table_name",
        "SELECT * INTO dbo.copy FROM dbo.table_name",
        "SELECT * FROM dbo.table_name; DROP TABLE dbo.table_name",
        "EXEC dbo.procedure",
        "WITH x AS (DELETE FROM dbo.table_name OUTPUT deleted.*) SELECT * FROM x",
        "INSERT INTO dbo.table_name VALUES (1)",
        "UPDATE dbo.table_name SET value = 1",
        "MERGE dbo.table_name AS target USING dbo.source AS source ON 1 = 1 "
        "WHEN MATCHED THEN DELETE;",
        "CREATE VIEW dbo.v AS SELECT 1 AS id",
        "TRUNCATE TABLE dbo.table_name",
        "KILL 51",
        "WAITFOR DELAY '00:00:01'",
        "SELECT * FROM other_database.dbo.table_name",
        "SELECT TOP (@n) * FROM dbo.table_name",
    ],
)
def test_destructive_or_unsafe_queries_are_blocked(
    guard: SqlGuard,
    query: str,
) -> None:
    with pytest.raises(SqlValidationError):
        guard.validate(query)


def test_semicolon_inside_string_is_not_multiple_statement(guard: SqlGuard) -> None:
    result = guard.validate("SELECT '; DELETE FROM dbo.x' AS text_value;")

    assert result.statement_type == "SELECT"


def test_default_limit_is_injected_and_large_limit_is_clamped(guard: SqlGuard) -> None:
    defaulted = guard.validate("SELECT * FROM dbo.table_name")
    clamped = guard.validate("SELECT TOP 9000 * FROM dbo.table_name")

    assert "TOP 1000" in defaulted.normalized_query
    assert "TOP 1000" in clamped.normalized_query
