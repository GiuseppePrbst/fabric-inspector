"""System service tests."""

from pathlib import Path

import pytest

from fabric_inspector.adapters.local_onelake import LocalOneLakeAdapter
from fabric_inspector.services.system import SystemService
from fabric_inspector.settings import Settings


@pytest.fixture(autouse=True)
def isolate_user_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep tests independent from the developer's per-user configuration."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))


def test_health_starts_without_fabric(tmp_path: Path) -> None:
    settings = Settings(
        environment="test",
        onelake_local_path_windows=tmp_path,
    )
    service = SystemService(settings, LocalOneLakeAdapter(settings))

    health = service.health()

    assert health.status == "degraded"
    capabilities = {item.name: item for item in health.capabilities}
    assert capabilities["mcp"].status == "available"
    assert capabilities["onelake_local"].status == "available"
    assert capabilities["fabric_sql"].status == "unavailable"
    assert capabilities["fabric_sql"].reason == "FABRIC_SQL_SERVER is not configured"


def test_safe_config_contains_flags_not_values(tmp_path: Path) -> None:
    settings = Settings(
        tenant_id="sensitive-tenant",
        client_id="sensitive-client",
        sql_server="sensitive-server",
        sql_database="sensitive-database",
        onelake_local_path_windows=tmp_path,
    )
    service = SystemService(settings, LocalOneLakeAdapter(settings))

    serialized = service.safe_config().model_dump_json()

    assert '"tenant_configured":true' in serialized
    assert "sensitive-tenant" not in serialized
    assert "sensitive-server" not in serialized
    assert str(tmp_path) not in serialized


def test_process_safe_config_is_combined_and_hides_identifiers(tmp_path: Path) -> None:
    partial = Settings(process_manifest_path=tmp_path / "private.json")
    assert (
        SystemService(partial, LocalOneLakeAdapter(partial)).safe_config().process_configured
        is False
    )
    complete = Settings(
        process_manifest_path=tmp_path / "private.json",
        process_log_table="private_schema.private_log",
    )
    serialized = (
        SystemService(
            complete,
            LocalOneLakeAdapter(complete),
        )
        .safe_config()
        .model_dump_json()
    )
    assert '"process_configured":true' in serialized
    assert "private_schema" not in serialized
    assert str(tmp_path) not in serialized


def test_connections_only_lists_configured_connection(tmp_path: Path) -> None:
    empty_settings = Settings(
        sql_server=None,
        sql_database=None,
        onelake_local_path_windows=tmp_path,
    )
    empty_service = SystemService(
        empty_settings,
        LocalOneLakeAdapter(empty_settings),
    )
    assert empty_service.connections().connections == []

    configured_settings = Settings(
        sql_server="server",
        sql_database="database",
    )
    configured_service = SystemService(
        configured_settings,
        LocalOneLakeAdapter(configured_settings),
    )
    connection = configured_service.connections().connections[0]
    assert connection.configured is True
    assert connection.status == "unchecked"


def test_health_is_healthy_when_every_capability_is_configured(tmp_path: Path) -> None:
    settings = Settings(
        environment="test",
        onelake_local_path_windows=tmp_path,
        sql_server="server",
        sql_database="database",
        workspace_name_allowlist="Synthetic Workspace",
    )

    health = SystemService(settings, LocalOneLakeAdapter(settings)).health()

    assert health.status == "healthy"
    assert all(item.status == "available" for item in health.capabilities)
    assert {item.name for item in health.capabilities} >= {"parquet_delta"}
