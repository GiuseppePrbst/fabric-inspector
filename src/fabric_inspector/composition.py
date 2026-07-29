"""Shared application composition for MCP and HTTP transports."""

from dataclasses import dataclass

from fabric_inspector.adapters.fabric_rest import FabricRestAdapter
from fabric_inspector.adapters.fabric_sql import FabricSqlAdapter
from fabric_inspector.adapters.local_onelake import LocalOneLakeAdapter
from fabric_inspector.graph.repository import GraphRepository
from fabric_inspector.graph.service import GraphService
from fabric_inspector.security.sql_audit import SqlAuditWriter
from fabric_inspector.security.sql_guard import SqlGuard
from fabric_inspector.services.fabric import FabricService
from fabric_inspector.services.onelake import OneLakeService
from fabric_inspector.services.process import ProcessService
from fabric_inspector.services.sql import SqlService
from fabric_inspector.services.system import SystemService
from fabric_inspector.settings import Settings


@dataclass(frozen=True)
class ApplicationServices:
    """Configured services shared by transport adapters."""

    settings: Settings
    system: SystemService
    onelake: OneLakeService
    sql: SqlService
    fabric: FabricService
    graph: GraphService
    process: ProcessService


def build_services(settings: Settings | None = None) -> ApplicationServices:
    """Build services without opening Fabric connections or reading file content."""
    runtime_settings = settings or Settings()
    onelake_adapter = LocalOneLakeAdapter(runtime_settings)
    sql_adapter = FabricSqlAdapter(runtime_settings)
    repository = GraphRepository(runtime_settings.db_path)
    fabric = FabricService(runtime_settings, FabricRestAdapter(runtime_settings))
    sql_guard = SqlGuard(
        max_rows=runtime_settings.sql_max_rows,
        max_query_characters=runtime_settings.sql_max_query_characters,
        max_referenced_objects=runtime_settings.sql_max_referenced_objects,
    )
    sql = SqlService(
        runtime_settings,
        sql_adapter,
        sql_guard,
        SqlAuditWriter(runtime_settings.sql_audit_path),
        repository,
    )
    onelake = OneLakeService(onelake_adapter)
    graph = GraphService(repository, fabric, runtime_settings, onelake)
    return ApplicationServices(
        settings=runtime_settings,
        system=SystemService(runtime_settings, onelake_adapter),
        onelake=onelake,
        sql=sql,
        fabric=fabric,
        graph=graph,
        process=ProcessService(runtime_settings, sql),
    )
