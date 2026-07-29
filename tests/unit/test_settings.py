"""Settings tests."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from fabric_inspector.settings import Settings


def test_defaults_without_external_configuration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FABRIC_INSPECTOR_CONFIG_FILE", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    settings = Settings()

    assert settings.sql_max_rows == 1000
    assert settings.sql_timeout_seconds == 30
    assert settings.onelake_parquet_max_footer_bytes == 16_777_216
    assert settings.onelake_delta_max_log_entries == 10_000
    assert settings.workspace_ids == ()
    assert settings.process_manifest_path is None
    assert settings.process_log_table is None


def test_environment_overrides_toml(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_file = tmp_path / "settings.toml"
    config_file.write_text(
        'environment = "from-toml"\nsql_max_rows = 500\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("FABRIC_INSPECTOR_CONFIG_FILE", str(config_file))
    monkeypatch.setenv("FABRIC_INSPECTOR_ENV", "from-env")

    settings = Settings()

    assert settings.environment == "from-env"
    assert settings.sql_max_rows == 500
    assert settings.config_file == config_file


def test_workspace_allowlist_is_normalized() -> None:
    settings = Settings(
        workspace_allowlist=" one, two ,, three ",
    )

    assert settings.workspace_ids == ("one", "two", "three")


def test_invalid_limit_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(sql_max_rows=0)
    with pytest.raises(ValidationError):
        Settings(onelake_parquet_max_footer_bytes=100)
    with pytest.raises(ValidationError):
        Settings(onelake_delta_max_log_entries=0)


def test_web_port_is_bounded() -> None:
    with pytest.raises(ValidationError):
        Settings(web_port=80)


def test_process_log_requires_schema_qualified_identifier() -> None:
    with pytest.raises(ValidationError):
        Settings(process_log_table="unsafe")
    with pytest.raises(ValidationError):
        Settings(process_log_table="dbo.safe; DROP TABLE x")


def test_service_principal_requires_identifiers() -> None:
    with pytest.raises(ValidationError):
        Settings(sql_auth_mode="service_principal")


def test_user_local_toml_is_loaded_outside_repository(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    local = tmp_path / "local"
    config = local / "fabric-inspector" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        'environment = "local-file"\nsql_auth_mode = "interactive"\n',
        encoding="utf-8",
    )
    monkeypatch.delenv("FABRIC_INSPECTOR_CONFIG_FILE", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local))

    settings = Settings()

    assert settings.environment == "local-file"
    assert settings.sql_auth_mode == "interactive"
