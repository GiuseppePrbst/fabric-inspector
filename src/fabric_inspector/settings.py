"""Validated settings loaded from environment, dotenv, TOML, and defaults."""

import os
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)


class Settings(BaseSettings):
    """Runtime configuration for the read-only MCP server."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        validate_default=True,
    )

    environment: str = Field(
        default="development",
        validation_alias=AliasChoices("FABRIC_INSPECTOR_ENV", "environment"),
    )
    config_file: Path | None = Field(
        default=None,
        validation_alias=AliasChoices("FABRIC_INSPECTOR_CONFIG_FILE", "config_file"),
    )
    tenant_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("FABRIC_TENANT_ID", "tenant_id"),
    )
    client_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("FABRIC_CLIENT_ID", "client_id"),
    )
    workspace_allowlist: str | None = Field(
        default=None,
        validation_alias=AliasChoices("FABRIC_WORKSPACE_ALLOWLIST", "workspace_allowlist"),
    )
    workspace_name_allowlist: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "FABRIC_WORKSPACE_NAME_ALLOWLIST",
            "workspace_name_allowlist",
        ),
    )
    fabric_rest_timeout_seconds: int = Field(
        default=30,
        ge=1,
        le=120,
        validation_alias=AliasChoices(
            "FABRIC_REST_TIMEOUT_SECONDS",
            "fabric_rest_timeout_seconds",
        ),
    )
    sql_server: str | None = Field(
        default=None,
        validation_alias=AliasChoices("FABRIC_SQL_SERVER", "sql_server"),
    )
    sql_database: str | None = Field(
        default=None,
        validation_alias=AliasChoices("FABRIC_SQL_DATABASE", "sql_database"),
    )
    sql_auth_mode: Literal[
        "azure_cli",
        "device_code",
        "default_azure_credential",
        "interactive",
        "service_principal",
    ] = Field(
        default="interactive",
        validation_alias=AliasChoices("FABRIC_SQL_AUTH_MODE", "sql_auth_mode"),
    )
    sql_max_rows: int = Field(
        default=1000,
        ge=1,
        le=100_000,
        validation_alias=AliasChoices("FABRIC_SQL_MAX_ROWS", "sql_max_rows"),
    )
    sql_timeout_seconds: int = Field(
        default=30,
        ge=1,
        le=600,
        validation_alias=AliasChoices(
            "FABRIC_SQL_TIMEOUT_SECONDS",
            "sql_timeout_seconds",
        ),
    )
    sql_max_response_bytes: int = Field(
        default=2_097_152,
        ge=1024,
        le=10_485_760,
        validation_alias=AliasChoices(
            "FABRIC_SQL_MAX_RESPONSE_BYTES",
            "sql_max_response_bytes",
        ),
    )
    sql_max_query_characters: int = Field(
        default=50_000,
        ge=100,
        le=1_000_000,
        validation_alias=AliasChoices(
            "FABRIC_SQL_MAX_QUERY_CHARACTERS",
            "sql_max_query_characters",
        ),
    )
    sql_max_referenced_objects: int = Field(
        default=20,
        ge=1,
        le=100,
        validation_alias=AliasChoices(
            "FABRIC_SQL_MAX_REFERENCED_OBJECTS",
            "sql_max_referenced_objects",
        ),
    )
    sql_allow_sensitive_output: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "FABRIC_SQL_ALLOW_SENSITIVE_OUTPUT",
            "sql_allow_sensitive_output",
        ),
    )
    sql_audit_path: Path = Field(
        default=Path(".data/sql-audit.jsonl"),
        validation_alias=AliasChoices("FABRIC_SQL_AUDIT_PATH", "sql_audit_path"),
    )
    sql_connection_alias: str = Field(
        default="Warehouse productivo",
        min_length=1,
        max_length=80,
        validation_alias=AliasChoices(
            "FABRIC_SQL_CONNECTION_ALIAS",
            "sql_connection_alias",
        ),
    )
    process_manifest_path: Path | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "FABRIC_INSPECTOR_PROCESS_MANIFEST_PATH",
            "process_manifest_path",
        ),
    )
    process_log_table: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$",
        validation_alias=AliasChoices(
            "FABRIC_INSPECTOR_PROCESS_LOG_TABLE",
            "process_log_table",
        ),
    )
    sql_environment_label: str = Field(
        default="PRD",
        min_length=1,
        max_length=40,
        validation_alias=AliasChoices(
            "FABRIC_SQL_ENVIRONMENT_LABEL",
            "sql_environment_label",
        ),
    )
    onelake_environment_label: str = Field(
        default="NO PRD",
        min_length=1,
        max_length=40,
        validation_alias=AliasChoices(
            "ONELAKE_ENVIRONMENT_LABEL",
            "onelake_environment_label",
        ),
    )
    sources_linked: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "FABRIC_INSPECTOR_SOURCES_LINKED",
            "sources_linked",
        ),
    )
    onelake_local_path_windows: Path | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ONELAKE_LOCAL_PATH_WINDOWS",
            "onelake_local_path_windows",
        ),
    )
    onelake_local_path_wsl: Path | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ONELAKE_LOCAL_PATH_WSL",
            "onelake_local_path_wsl",
        ),
    )
    db_path: Path = Field(
        default=Path(".data/fabric-inspector.duckdb"),
        validation_alias=AliasChoices("FABRIC_INSPECTOR_DB_PATH", "db_path"),
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        validation_alias=AliasChoices("FABRIC_INSPECTOR_LOG_LEVEL", "log_level"),
    )
    web_port: int = Field(
        default=8765,
        ge=1024,
        le=65_535,
        validation_alias=AliasChoices("FABRIC_INSPECTOR_WEB_PORT", "web_port"),
    )
    onelake_max_results: int = Field(
        default=200,
        ge=1,
        le=200,
        validation_alias=AliasChoices(
            "FABRIC_INSPECTOR_ONELAKE_MAX_RESULTS",
            "onelake_max_results",
        ),
    )
    onelake_max_depth: int = Field(
        default=3,
        ge=0,
        le=3,
        validation_alias=AliasChoices(
            "FABRIC_INSPECTOR_ONELAKE_MAX_DEPTH",
            "onelake_max_depth",
        ),
    )
    onelake_text_max_bytes: int = Field(
        default=262_144,
        ge=1,
        le=10_485_760,
        validation_alias=AliasChoices(
            "FABRIC_INSPECTOR_ONELAKE_TEXT_MAX_BYTES",
            "onelake_text_max_bytes",
        ),
    )
    onelake_parquet_max_footer_bytes: int = Field(
        default=16_777_216,
        ge=1024,
        le=67_108_864,
        validation_alias=AliasChoices(
            "FABRIC_INSPECTOR_ONELAKE_PARQUET_MAX_FOOTER_BYTES",
            "onelake_parquet_max_footer_bytes",
        ),
    )
    onelake_delta_max_log_entries: int = Field(
        default=10_000,
        ge=1,
        le=100_000,
        validation_alias=AliasChoices(
            "FABRIC_INSPECTOR_ONELAKE_DELTA_MAX_LOG_ENTRIES",
            "onelake_delta_max_log_entries",
        ),
    )

    @field_validator(
        "tenant_id",
        "client_id",
        "workspace_allowlist",
        "workspace_name_allowlist",
        "sql_server",
        "sql_database",
        "process_log_table",
        mode="before",
    )
    @classmethod
    def empty_string_is_none(cls, value: object) -> object:
        """Treat blank optional configuration values as absent."""
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def validate_service_principal(self) -> "Settings":
        """Require identifiers when service-principal mode is explicit."""
        if self.sql_auth_mode == "service_principal" and not (self.tenant_id and self.client_id):
            raise ValueError(
                "service_principal auth requires FABRIC_TENANT_ID and FABRIC_CLIENT_ID"
            )
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Apply init, environment, dotenv, TOML, secrets, then defaults."""
        sources: list[PydanticBaseSettingsSource] = [
            init_settings,
            env_settings,
            dotenv_settings,
        ]
        config_path = os.getenv("FABRIC_INSPECTOR_CONFIG_FILE")
        if config_path:
            sources.append(TomlConfigSettingsSource(settings_cls, toml_file=config_path))
        elif (local_config := cls._local_config_path()) and local_config.is_file():
            sources.append(TomlConfigSettingsSource(settings_cls, toml_file=local_config))
        sources.append(file_secret_settings)
        return tuple(sources)

    @staticmethod
    def _local_config_path() -> Path | None:
        """Return the optional per-user TOML path outside the repository."""
        local_app_data = os.getenv("LOCALAPPDATA")
        if not local_app_data:
            return None
        return Path(local_app_data) / "fabric-inspector" / "config.toml"

    @property
    def workspace_ids(self) -> tuple[str, ...]:
        """Return normalized workspace allowlist entries."""
        if not self.workspace_allowlist:
            return ()
        return tuple(item.strip() for item in self.workspace_allowlist.split(",") if item.strip())

    @property
    def workspace_names(self) -> tuple[str, ...]:
        """Return exact workspace names allowed for REST inspection."""
        if not self.workspace_name_allowlist:
            return ()
        return tuple(
            item.strip() for item in self.workspace_name_allowlist.split(",") if item.strip()
        )
