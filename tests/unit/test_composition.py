"""Shared composition tests."""

from pathlib import Path

from fabric_inspector.composition import build_services
from fabric_inspector.settings import Settings


def test_build_services_shares_one_settings_instance(tmp_path: Path) -> None:
    settings = Settings(
        environment="test",
        onelake_local_path_windows=tmp_path,
        db_path=tmp_path / "cache.duckdb",
    )

    services = build_services(settings)

    assert services.settings is settings
    assert services.system.health().environment == "test"
    assert services.onelake.status().status == "available"
