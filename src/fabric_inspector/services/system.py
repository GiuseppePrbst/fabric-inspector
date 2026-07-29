"""System and configuration inspection services."""

from datetime import UTC, datetime

from fabric_inspector import __version__
from fabric_inspector.adapters.local_onelake import LocalOneLakeAdapter
from fabric_inspector.models import (
    CapabilityStatus,
    ConnectionsData,
    ConnectionSummary,
    HealthData,
    SafeConfigData,
)
from fabric_inspector.settings import Settings


class SystemService:
    """Build safe configuration, connection, and health views."""

    def __init__(self, settings: Settings, onelake: LocalOneLakeAdapter) -> None:
        self._settings = settings
        self._onelake = onelake

    def health(self) -> HealthData:
        """Return health without requiring Fabric configuration."""
        onelake_status = self._onelake.status()
        formats_available, formats_reason = self._onelake.format_inspection_status()
        capabilities = [
            CapabilityStatus(name="mcp", status="available"),
            CapabilityStatus(name="configuration", status="available"),
            CapabilityStatus(
                name="onelake_local",
                status=onelake_status.status,
                reason=onelake_status.reason,
            ),
            CapabilityStatus(
                name="fabric_sql",
                status=(
                    "available"
                    if self._settings.sql_server and self._settings.sql_database
                    else "unavailable"
                ),
                reason=(
                    None
                    if self._settings.sql_server and self._settings.sql_database
                    else self._sql_unavailable_reason()
                ),
            ),
            CapabilityStatus(
                name="fabric_rest",
                status=(
                    "available"
                    if self._settings.workspace_names or self._settings.workspace_ids
                    else "unavailable"
                ),
                reason=(
                    None
                    if self._settings.workspace_names or self._settings.workspace_ids
                    else "A Fabric workspace allowlist is not configured"
                ),
            ),
            CapabilityStatus(
                name="parquet_delta",
                status="available" if formats_available else "unavailable",
                reason=formats_reason,
            ),
            CapabilityStatus(
                name="lineage_graph",
                status="available",
                reason=None,
            ),
        ]
        if self._settings.process_manifest_path and self._settings.process_log_table:
            capabilities.append(CapabilityStatus(name="process_dashboard", status="available"))
        degraded = any(item.status == "unavailable" for item in capabilities)
        return HealthData(
            status="degraded" if degraded else "healthy",
            version=__version__,
            environment=self._settings.environment,
            checked_at=datetime.now(tz=UTC),
            capabilities=capabilities,
        )

    def safe_config(self) -> SafeConfigData:
        """Return limits and configured flags without values or secrets."""
        configured_root = (
            self._settings.onelake_local_path_windows
            if self._onelake.detect_root()[1] == "windows"
            else self._settings.onelake_local_path_wsl
        )
        return SafeConfigData(
            environment=self._settings.environment,
            log_level=self._settings.log_level,
            sql_server_configured=self._settings.sql_server is not None,
            sql_database_configured=self._settings.sql_database is not None,
            tenant_configured=self._settings.tenant_id is not None,
            client_configured=self._settings.client_id is not None,
            workspace_allowlist_count=(
                len(self._settings.workspace_ids) + len(self._settings.workspace_names)
            ),
            sql_max_rows=self._settings.sql_max_rows,
            sql_timeout_seconds=self._settings.sql_timeout_seconds,
            sql_max_response_bytes=self._settings.sql_max_response_bytes,
            sql_max_query_characters=self._settings.sql_max_query_characters,
            sql_max_referenced_objects=self._settings.sql_max_referenced_objects,
            sql_sensitive_output_enabled=self._settings.sql_allow_sensitive_output,
            onelake_path_configured=configured_root is not None,
            onelake_max_results=self._settings.onelake_max_results,
            onelake_max_depth=self._settings.onelake_max_depth,
            onelake_text_max_bytes=self._settings.onelake_text_max_bytes,
            onelake_parquet_max_footer_bytes=(self._settings.onelake_parquet_max_footer_bytes),
            onelake_delta_max_log_entries=self._settings.onelake_delta_max_log_entries,
            graph_db_configured=bool(self._settings.db_path),
            sources_linked=self._settings.sources_linked,
            sql_environment_label=self._settings.sql_environment_label,
            onelake_environment_label=self._settings.onelake_environment_label,
            process_configured=bool(
                self._settings.process_manifest_path and self._settings.process_log_table
            ),
        )

    def connections(self) -> ConnectionsData:
        """List configured logical connections without attempting network access."""
        if not (self._settings.sql_server or self._settings.sql_database):
            return ConnectionsData(connections=[])
        configured = bool(self._settings.sql_server and self._settings.sql_database)
        reason = (
            "Live status has not been checked"
            if configured
            else "FABRIC_SQL_SERVER and FABRIC_SQL_DATABASE must both be configured"
        )
        return ConnectionsData(
            connections=[
                ConnectionSummary(
                    name="fabric_sql_default",
                    kind="fabric_sql",
                    configured=configured,
                    status="unchecked" if configured else "unavailable",
                    reason=reason,
                )
            ]
        )

    def _sql_unavailable_reason(self) -> str:
        if not self._settings.sql_server:
            return "FABRIC_SQL_SERVER is not configured"
        if not self._settings.sql_database:
            return "FABRIC_SQL_DATABASE is not configured"
        return "Fabric SQL configuration is incomplete"
