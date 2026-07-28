"""mssql-python adapter tests with a fully synthetic driver."""

from pathlib import Path
from typing import Any

import mssql_python
import pytest

from fabric_inspector.adapters.fabric_sql import FabricSqlAdapter
from fabric_inspector.settings import Settings


class FakeConnection:
    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class FakeCursor:
    description = (("id",),)

    def __init__(self, _connection: object, *, timeout: int) -> None:
        self.timeout = timeout
        self._returned = False

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def execute(self, _sql: str, *_params: object) -> None:
        return None

    def fetchmany(self, _size: int) -> list[tuple[int]]:
        if self._returned:
            return []
        self._returned = True
        return [(1,)]


def test_adapter_uses_interactive_entra_and_validates_certificate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, Any] = {}

    def fake_connect(**kwargs: Any) -> FakeConnection:
        captured.update(kwargs)
        return FakeConnection()

    monkeypatch.setattr(mssql_python, "connect", fake_connect)
    monkeypatch.setattr(mssql_python, "Cursor", FakeCursor)
    settings = Settings(
        sql_server="synthetic-server",
        sql_database="synthetic-database",
        sql_auth_mode="interactive",
        sql_audit_path=tmp_path / "audit.jsonl",
    )

    result = FabricSqlAdapter(settings).execute("SELECT TOP 1 1", max_rows=1)

    assert result.rows == [[1]]
    assert captured["authentication"] == "ActiveDirectoryInteractive"
    assert captured["encrypt"] == "yes"
    assert captured["trust_server_certificate"] == "no"
    assert captured["application_intent"] == "ReadOnly"
