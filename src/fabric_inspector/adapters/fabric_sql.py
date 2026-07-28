"""Read-only Microsoft Fabric SQL adapter using mssql-python."""

import json
import shutil
import subprocess
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from time import perf_counter
from typing import Any, Literal
from uuid import UUID

import mssql_python

from fabric_inspector.errors import (
    CapabilityUnavailableError,
    ConfigurationError,
    SqlExecutionError,
)
from fabric_inspector.models import (
    SqlColumn,
    SqlHealthData,
    SqlInventoryItem,
    SqlObjectDescriptionData,
    SqlObjectSummary,
)
from fabric_inspector.settings import Settings


@dataclass(frozen=True)
class RawSqlResult:
    """Bounded, JSON-safe rows returned by the driver."""

    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    elapsed_ms: float
    response_bytes: int


class FabricSqlAdapter:
    """Open short-lived, encrypted, read-only Fabric SQL connections."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def health(self) -> SqlHealthData:
        """Perform an explicit live connection and minimal query check."""
        checked_at = datetime.now(tz=UTC)
        started = perf_counter()
        try:
            result = self.execute("SELECT TOP 1 1 AS ok", max_rows=1)
            if not result.rows:
                raise SqlExecutionError("SQL health query returned no result")
        except (CapabilityUnavailableError, ConfigurationError, SqlExecutionError) as exc:
            return SqlHealthData(
                status="unavailable",
                connection_alias=self._settings.sql_connection_alias,
                authentication=self._authentication_label(),
                checked_at=checked_at,
                reason=exc.safe_message,
            )
        return SqlHealthData(
            status="available",
            connection_alias=self._settings.sql_connection_alias,
            authentication=self._authentication_label(),
            checked_at=checked_at,
            latency_ms=round((perf_counter() - started) * 1000, 2),
        )

    def list_schemas(self, *, limit: int) -> list[str]:
        """List user-visible schemas."""
        result = self.execute(
            (
                f"SELECT TOP {limit} SCHEMA_NAME "
                "FROM INFORMATION_SCHEMA.SCHEMATA ORDER BY SCHEMA_NAME"
            ),
            max_rows=limit,
        )
        return [str(row[0]) for row in result.rows]

    def list_objects(
        self,
        *,
        kind: str | None,
        schema: str | None,
        search: str | None,
        limit: int,
    ) -> tuple[list[SqlInventoryItem], bool]:
        """List bounded tables and views using parameterized catalog filters."""
        clauses: list[str] = []
        params: list[Any] = []
        if kind == "table":
            clauses.append("TABLE_TYPE = 'BASE TABLE'")
        elif kind == "view":
            clauses.append("TABLE_TYPE = 'VIEW'")
        if schema:
            clauses.append("TABLE_SCHEMA = ?")
            params.append(schema)
        if search:
            clauses.append("TABLE_NAME LIKE ?")
            params.append(f"%{search}%")
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        result = self.execute(
            (
                "WITH column_counts AS ("
                " SELECT TABLE_SCHEMA, TABLE_NAME, COUNT_BIG(*) AS column_count,"
                " SUM(CASE WHEN DATA_TYPE IN "
                "('date','datetime','datetime2','datetimeoffset','smalldatetime') "
                "THEN 1 ELSE 0 END) AS temporal_column_count"
                " FROM INFORMATION_SCHEMA.COLUMNS GROUP BY TABLE_SCHEMA, TABLE_NAME"
                ") "
                f"SELECT TOP {limit + 1} i.TABLE_SCHEMA, i.TABLE_NAME, i.TABLE_TYPE, "
                "t.create_date, t.modify_date, "
                "COALESCE(c.column_count, 0), COALESCE(c.temporal_column_count, 0) "
                "FROM INFORMATION_SCHEMA.TABLES AS i "
                "LEFT JOIN sys.schemas AS s ON s.name = i.TABLE_SCHEMA "
                "LEFT JOIN sys.tables AS t "
                "ON t.schema_id = s.schema_id AND t.name = i.TABLE_NAME "
                "LEFT JOIN column_counts AS c "
                "ON c.TABLE_SCHEMA = i.TABLE_SCHEMA AND c.TABLE_NAME = i.TABLE_NAME"
                f"{where.replace('TABLE_', 'i.TABLE_')} "
                "ORDER BY i.TABLE_SCHEMA, i.TABLE_NAME"
            ),
            params=tuple(params),
            max_rows=limit + 1,
        )
        truncated = len(result.rows) > limit or result.truncated
        rows = result.rows[:limit]
        return (
            [
                SqlInventoryItem(
                    schema=str(row[0]),
                    name=str(row[1]),
                    kind="view" if str(row[2]).upper() == "VIEW" else "table",
                    source_status="live",
                    catalog_created_at=_datetime_value(row[3]),
                    catalog_modified_at=_datetime_value(row[4]),
                    column_count=int(row[5]),
                    temporal_column_count=int(row[6]),
                )
                for row in rows
            ],
            truncated,
        )

    def describe_object(self, *, schema: str, name: str) -> SqlObjectDescriptionData:
        """Describe columns and an authorized view definition."""
        object_result = self.execute(
            (
                "SELECT TOP 1 TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ?"
            ),
            params=(schema, name),
            max_rows=1,
        )
        if not object_result.rows:
            raise SqlExecutionError("SQL object was not found or is not visible")
        kind: Literal["table", "view"] = (
            "view" if str(object_result.rows[0][0]).upper() == "VIEW" else "table"
        )
        column_result = self.execute(
            (
                "SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE, ORDINAL_POSITION, "
                "CHARACTER_MAXIMUM_LENGTH, NUMERIC_PRECISION, NUMERIC_SCALE "
                "FROM INFORMATION_SCHEMA.COLUMNS "
                "WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ? "
                "ORDER BY ORDINAL_POSITION"
            ),
            params=(schema, name),
            max_rows=1000,
        )
        columns = [
            SqlColumn(
                name=str(row[0]),
                data_type=str(row[1]),
                nullable=str(row[2]).upper() == "YES",
                ordinal=int(row[3]),
                max_length=int(row[4]) if row[4] is not None else None,
                precision=int(row[5]) if row[5] is not None else None,
                scale=int(row[6]) if row[6] is not None else None,
            )
            for row in column_result.rows
        ]
        view_definition: str | None = None
        if kind == "view":
            view_result = self.execute(
                (
                    "SELECT TOP 1 VIEW_DEFINITION FROM INFORMATION_SCHEMA.VIEWS "
                    "WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ?"
                ),
                params=(schema, name),
                max_rows=1,
            )
            if view_result.rows and view_result.rows[0][0] is not None:
                view_definition = str(view_result.rows[0][0])
        return SqlObjectDescriptionData(
            object=SqlObjectSummary(schema=schema, name=name, kind=kind),
            columns=columns,
            view_definition=view_definition,
        )

    def execute(
        self,
        sql: str,
        *,
        params: tuple[Any, ...] = (),
        max_rows: int,
        max_bytes: int | None = None,
    ) -> RawSqlResult:
        """Execute validated or internal SQL and return bounded JSON-safe rows."""
        response_limit = max_bytes or self._settings.sql_max_response_bytes
        started = perf_counter()
        try:
            with (
                self._connect() as connection,
                mssql_python.Cursor(
                    connection,
                    timeout=self._settings.sql_timeout_seconds,
                ) as cursor,
            ):
                cursor.execute(sql, *params)
                columns = [str(item[0]) for item in (cursor.description or ())]
                rows: list[list[Any]] = []
                response_bytes = 0
                truncated = False
                while len(rows) <= max_rows:
                    batch = cursor.fetchmany(min(100, max_rows + 1 - len(rows)))
                    if not batch:
                        break
                    for raw_row in batch:
                        row = [_json_value(value) for value in raw_row]
                        row_bytes = len(
                            json.dumps(row, ensure_ascii=False, default=str).encode("utf-8")
                        )
                        if len(rows) >= max_rows or response_bytes + row_bytes > response_limit:
                            truncated = True
                            break
                        rows.append(row)
                        response_bytes += row_bytes
                    if truncated:
                        break
        except (CapabilityUnavailableError, ConfigurationError):
            raise
        except mssql_python.Error as exc:
            raise SqlExecutionError(
                "SQL connection, authentication, permission or execution failed"
            ) from exc
        except OSError as exc:
            raise SqlExecutionError("SQL network operation failed") from exc
        return RawSqlResult(
            columns=columns,
            rows=rows,
            truncated=truncated,
            elapsed_ms=round((perf_counter() - started) * 1000, 2),
            response_bytes=response_bytes,
        )

    def _connect(self) -> Any:
        self._require_configuration()
        authentication = self._authentication_value()
        try:
            return mssql_python.connect(
                server=self._settings.sql_server,
                database=self._settings.sql_database,
                authentication=authentication,
                encrypt="yes",
                trust_server_certificate="no",
                application_intent="ReadOnly",
                timeout=self._settings.sql_timeout_seconds,
                autocommit=True,
            )
        except mssql_python.Error as exc:
            raise SqlExecutionError("SQL authentication or connection failed") from exc

    def _require_configuration(self) -> None:
        if not self._settings.sql_server:
            raise CapabilityUnavailableError("FABRIC_SQL_SERVER is not configured")
        if not self._settings.sql_database:
            raise CapabilityUnavailableError("FABRIC_SQL_DATABASE is not configured")
        if self._settings.sql_auth_mode == "azure_cli":
            executable = shutil.which("az")
            if not executable:
                raise CapabilityUnavailableError("Azure CLI is not installed or not on PATH")
            try:
                result = subprocess.run(
                    [executable, "account", "show", "--output", "none"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise CapabilityUnavailableError("Azure CLI session could not be checked") from exc
            if result.returncode != 0:
                raise CapabilityUnavailableError("Azure CLI is not signed in")
        if self._settings.sql_auth_mode == "service_principal":
            raise ConfigurationError(
                "Service-principal SQL authentication is not enabled in this increment"
            )

    def _authentication_value(self) -> str:
        return {
            "azure_cli": "ActiveDirectoryDefault",
            "default_azure_credential": "ActiveDirectoryDefault",
            "device_code": "ActiveDirectoryDeviceCode",
            "interactive": "ActiveDirectoryInteractive",
        }.get(self._settings.sql_auth_mode, "ActiveDirectoryDefault")

    def _authentication_label(self) -> str:
        return {
            "azure_cli": "Microsoft Entra via Azure CLI",
            "default_azure_credential": "Microsoft Entra Default",
            "device_code": "Microsoft Entra Device Code",
            "interactive": "Microsoft Entra Interactive",
            "service_principal": "Microsoft Entra Service Principal",
        }[self._settings.sql_auth_mode]


def quote_identifier(value: str) -> str:
    """Quote a catalog-verified T-SQL identifier."""
    if not value or len(value) > 128 or "\x00" in value:
        raise SqlExecutionError("SQL object identifier is invalid")
    return f"[{value.replace(']', ']]')}]"


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, bytes):
        return f"<binary:{len(value)} bytes>"
    return str(value)


def _datetime_value(value: Any) -> datetime | None:
    if value is None:
        return None
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
