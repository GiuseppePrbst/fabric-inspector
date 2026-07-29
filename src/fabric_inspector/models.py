"""Pydantic contracts shared by services and MCP tools."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ErrorPayload(BaseModel):
    """Safe error returned to an MCP client."""

    code: str
    message: str
    correlation_id: str
    details: dict[str, Any] = Field(default_factory=dict)


class ToolResponse[T](BaseModel):
    """Uniform structured MCP response."""

    status: Literal["ok", "unavailable", "error"]
    data: T | None = None
    error: ErrorPayload | None = None


class CapabilityStatus(BaseModel):
    """Availability of one server capability."""

    name: str
    status: Literal["available", "unavailable"]
    reason: str | None = None


class HealthData(BaseModel):
    """Server health snapshot."""

    status: Literal["healthy", "degraded"]
    version: str
    environment: str
    checked_at: datetime
    capabilities: list[CapabilityStatus]


class DashboardData(BaseModel):
    """Aggregated local dashboard snapshot."""

    health: HealthData
    config: "SafeConfigData"
    connections: "ConnectionsData"
    onelake: "OneLakeStatusData"


class SafeConfigData(BaseModel):
    """Non-sensitive runtime configuration view."""

    environment: str
    log_level: str
    sql_server_configured: bool
    sql_database_configured: bool
    tenant_configured: bool
    client_configured: bool
    workspace_allowlist_count: int
    sql_max_rows: int
    sql_timeout_seconds: int
    sql_max_response_bytes: int
    sql_max_query_characters: int
    sql_max_referenced_objects: int
    sql_sensitive_output_enabled: bool
    onelake_path_configured: bool
    onelake_max_results: int
    onelake_max_depth: int
    onelake_text_max_bytes: int
    onelake_parquet_max_footer_bytes: int
    onelake_delta_max_log_entries: int
    graph_db_configured: bool
    sources_linked: bool
    sql_environment_label: str
    onelake_environment_label: str
    process_configured: bool


class ConnectionSummary(BaseModel):
    """Safe summary of a configured connection."""

    name: str
    kind: Literal["fabric_sql"]
    configured: bool
    status: Literal["available", "unavailable", "unchecked"]
    reason: str


class ConnectionsData(BaseModel):
    """Configured connection summaries."""

    connections: list[ConnectionSummary]


class OneLakeStatusData(BaseModel):
    """Status of the local OneLake auxiliary source."""

    status: Literal["available", "unavailable"]
    platform: Literal["windows", "wsl", "other"]
    path_configured: bool
    path_exists: bool
    path_accessible: bool
    root_path: str | None
    reason: str | None = None


class OneLakeEntry(BaseModel):
    """Safe metadata for one local OneLake entry."""

    path: str
    kind: Literal["file", "directory", "other"]
    size_bytes: int | None
    modified_at: datetime | None
    extension: str | None
    availability: Literal["local", "placeholder", "unknown"]


class OneLakeListData(BaseModel):
    """Bounded OneLake directory listing."""

    root: str
    path: str
    entries: list[OneLakeEntry]
    truncated: bool


class OneLakeFileInfoData(BaseModel):
    """Metadata for one OneLake path."""

    root: str
    entry: OneLakeEntry


class WebOneLakeListData(BaseModel):
    """OneLake listing without the absolute synchronization root."""

    path: str
    entries: list[OneLakeEntry]
    truncated: bool


class WebOneLakeFileInfoData(BaseModel):
    """OneLake metadata without the absolute synchronization root."""

    entry: OneLakeEntry


class OneLakeTextData(BaseModel):
    """Bounded UTF-8 text preview."""

    root: str
    path: str
    content: str
    bytes_read: int
    encoding: Literal["utf-8", "utf-8-sig"]


class OneLakeListInput(BaseModel):
    """Input for bounded OneLake listing."""

    path: str = ""
    recursive: bool = False
    max_depth: int = Field(default=0, ge=0, le=3)
    max_results: int = Field(default=200, ge=1, le=200)
    extensions: list[str] | None = None
    availability: Literal["local", "placeholder", "unknown"] | None = None


class OneLakePathInput(BaseModel):
    """Input selecting one relative OneLake path."""

    path: str = Field(min_length=1)


class OneLakeReadTextInput(OneLakePathInput):
    """Input for bounded text reading."""

    max_bytes: int | None = Field(default=None, ge=1, le=10_485_760)


class OneLakeSchemaField(BaseModel):
    """One metadata-only field from a local columnar format."""

    name: str
    data_type: str
    nullable: bool


class OneLakeParquetInspectionData(BaseModel):
    """Bounded Parquet footer metadata without data rows."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    path: str
    size_bytes: int
    row_count: int
    row_group_count: int
    column_count: int
    metadata_bytes: int
    format_version: str | None = None
    created_by: str | None = None
    schema_fields: list[OneLakeSchemaField] = Field(
        alias="schema",
        serialization_alias="schema",
    )
    inspected_at: datetime


class OneLakeDeltaInspectionData(BaseModel):
    """Delta transaction-log metadata without table rows."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    path: str
    version: int
    name: str | None = None
    description: str | None = None
    created_at: datetime | None = None
    partition_columns: list[str]
    active_file_count: int
    min_reader_version: int
    min_writer_version: int
    reader_features: list[str]
    writer_features: list[str]
    configuration_keys: list[str]
    schema_fields: list[OneLakeSchemaField] = Field(
        alias="schema",
        serialization_alias="schema",
    )
    inspected_at: datetime


class SqlConnectionInput(BaseModel):
    """Input selecting the single configured SQL connection."""

    connection: str = Field(default="fabric_sql_default", min_length=1, max_length=80)


class SqlCatalogInput(SqlConnectionInput):
    """Input for bounded catalog searches."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    schema_name: str | None = Field(
        default=None,
        alias="schema",
        serialization_alias="schema",
        max_length=128,
    )
    search: str | None = Field(default=None, max_length=128)
    limit: int = Field(default=1000, ge=1, le=1000)
    source: Literal["live", "cache"] = "live"


class SqlObjectInput(SqlConnectionInput):
    """Input selecting a schema-qualified SQL object."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    schema_name: str = Field(
        alias="schema",
        serialization_alias="schema",
        min_length=1,
        max_length=128,
    )
    name: str = Field(min_length=1, max_length=128)


class SqlSampleInput(SqlObjectInput):
    """Input for a bounded table or view sample."""

    max_rows: int = Field(default=100, ge=1, le=1000)
    include_sensitive: bool = False


class SqlProfileInput(SqlObjectInput):
    """Input for bounded sample statistics."""

    sample_rows: int = Field(default=1000, ge=1, le=10_000)
    exact_count: bool = False


class SqlTableAuditInput(SqlObjectInput):
    """Input for one explicit aggregate-only table audit."""

    freshness_column: str | None = Field(default=None, max_length=128)


class SqlQueryInput(SqlConnectionInput):
    """Input for validating or executing one read-only query."""

    query: str = Field(min_length=1, max_length=1_000_000)
    max_rows: int | None = Field(default=None, ge=1, le=100_000)
    preview: bool = False
    include_sensitive: bool = False


class SqlColumn(BaseModel):
    """Metadata for a SQL object column."""

    name: str
    data_type: str
    nullable: bool
    ordinal: int
    max_length: int | None = None
    precision: int | None = None
    scale: int | None = None
    sensitive: bool = False


class SqlObjectSummary(BaseModel):
    """Safe catalog summary for a SQL table or view."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    schema_name: str = Field(alias="schema", serialization_alias="schema")
    name: str
    kind: Literal["table", "view"]


class SqlInventoryItem(SqlObjectSummary):
    """Auditable SQL object metadata without corporate rows."""

    source_status: Literal["live", "cache", "unknown"] = "unknown"
    observed_at: datetime | None = None
    catalog_created_at: datetime | None = None
    catalog_modified_at: datetime | None = None
    column_count: int = 0
    temporal_column_count: int = 0
    subdomain: str | None = None
    subdomain_origin: Literal["inferred"] | None = None
    exact_row_count: int | None = None
    freshness_column: str | None = None
    data_freshness_at: datetime | None = None
    metrics_measured_at: datetime | None = None
    upstream_count: int = 0
    downstream_count: int = 0
    hygiene_signals: list[str] = Field(default_factory=list)


class SqlCatalogData(BaseModel):
    """Bounded SQL catalog response."""

    schemas: list[str]
    objects: list[SqlInventoryItem]
    truncated: bool
    source_status: Literal["live", "cache", "unknown"] = "unknown"
    observed_at: datetime | None = None


class SqlObjectDescriptionData(BaseModel):
    """Column and optional view metadata for one object."""

    object: SqlObjectSummary
    columns: list[SqlColumn]
    view_definition: str | None = None


class SqlHealthData(BaseModel):
    """Live, manually requested SQL connection status."""

    status: Literal["available", "unavailable"]
    connection_alias: str
    authentication: str
    checked_at: datetime
    latency_ms: float | None = None
    reason: str | None = None


class SqlValidationData(BaseModel):
    """Result of AST-based read-only query validation."""

    allowed: bool
    statement_type: str
    normalized_query: str
    max_rows: int | None
    referenced_object_count: int
    warnings: list[str] = Field(default_factory=list)


class SqlQueryResult(BaseModel):
    """Bounded SQL query result."""

    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    elapsed_ms: float
    response_bytes: int
    omitted_columns: list[str] = Field(default_factory=list)
    query_fingerprint: str
    preview: SqlValidationData | None = None


class SqlProfileData(BaseModel):
    """Bounded, sample-based SQL object profile."""

    object: SqlObjectSummary
    sample_rows: int
    exact_row_count: int | None = None
    null_counts: dict[str, int]
    distinct_counts: dict[str, int]


class SqlTableAuditData(BaseModel):
    """Latest aggregate-only measurement for one SQL table."""

    object: SqlObjectSummary
    exact_row_count: int
    freshness_column: str | None = None
    data_freshness_at: datetime | None = None
    measured_at: datetime
    source_status: Literal["live"] = "live"
    hygiene_signals: list[str] = Field(default_factory=list)


class FabricWorkspace(BaseModel):
    """Safe Fabric workspace properties."""

    id: str
    display_name: str
    description: str | None = None
    workspace_type: str | None = None


class FabricItem(BaseModel):
    """Safe Fabric item properties."""

    id: str
    workspace_id: str
    display_name: str
    item_type: str
    description: str | None = None
    folder_id: str | None = None


class FabricWorkspaceInput(BaseModel):
    """Select a configured workspace by exact display name."""

    workspace_name: str | None = Field(default=None, max_length=256)


class FabricItemInput(FabricWorkspaceInput):
    """Select one Fabric item."""

    item_id: str = Field(min_length=1, max_length=80)


class FabricSearchInput(FabricWorkspaceInput):
    """Search bounded Fabric items."""

    search: str = Field(min_length=1, max_length=128)
    item_type: str | None = Field(default=None, max_length=80)
    limit: int = Field(default=200, ge=1, le=1000)


class FabricItemListData(BaseModel):
    """Bounded Fabric item list."""

    workspace: FabricWorkspace
    items: list[FabricItem]
    truncated: bool = False


class FabricWorkspaceListData(BaseModel):
    """Bounded Fabric workspace list."""

    workspaces: list[FabricWorkspace]
    truncated: bool = False


class GraphNode(BaseModel):
    """Technical graph node."""

    id: str
    node_type: str
    name: str
    qualified_name: str | None = None
    workspace_id: str | None = None
    origin: Literal["official", "declared", "detected", "inferred"]
    detected_at: datetime
    updated_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    """Technical graph edge with evidence and provenance."""

    id: str
    source_id: str
    target_id: str
    relation_type: str
    evidence: str | None = None
    method: str
    origin: Literal["official", "declared", "detected", "inferred"]
    confidence: float = Field(ge=0, le=1)
    detected_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphScanInput(FabricWorkspaceInput):
    """Run one explicit read-only workspace graph scan."""

    include_relations: bool = True
    max_items: int = Field(default=1000, ge=1, le=5000)


class GraphQueryInput(BaseModel):
    """Select a graph neighborhood."""

    node_id: str = Field(min_length=1, max_length=512)
    depth: int = Field(default=1, ge=1, le=3)
    limit: int = Field(default=100, ge=1, le=100)


class GraphSearchInput(BaseModel):
    """Search graph nodes."""

    search: str = Field(min_length=1, max_length=128)
    node_type: str | None = Field(default=None, max_length=80)
    limit: int = Field(default=100, ge=1, le=100)


class GraphNeighborhood(BaseModel):
    """Cycle-safe graph neighborhood."""

    center_id: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    truncated: bool = False


class GraphScanData(BaseModel):
    """Summary of one local graph cache refresh."""

    workspace: FabricWorkspace
    node_count: int
    edge_count: int
    scanned_at: datetime
    source_status: Literal["live"] = "live"


class GraphExportInput(GraphQueryInput):
    """Export a bounded neighborhood."""

    format: Literal["json", "mermaid"] = "json"


class GraphExportData(BaseModel):
    """Text graph export."""

    format: Literal["json", "mermaid"]
    content: str


class WebSessionData(BaseModel):
    """Ephemeral browser session data for protected local POSTs."""

    csrf_token: str


class ProcessStage(BaseModel):
    """One declared process stage."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9][a-z0-9-]*$")
    label: str = Field(min_length=1, max_length=160)
    notebook: str | None = Field(default=None, max_length=256)
    kind: Literal["automatic", "conditional", "manual", "external", "future"]
    inputs: list[str] = Field(default_factory=list, max_length=100)
    outputs: list[str] = Field(default_factory=list, max_length=100)
    warnings: list[str] = Field(default_factory=list, max_length=50)


class ProcessDependency(BaseModel):
    """One declared process edge."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=80)
    kind: Literal["required", "manual-reingest", "diagnostic", "future"]


class ProcessDefinition(BaseModel):
    """Bounded external process manifest."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    process_id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    entrypoint: str = Field(min_length=1, max_length=256)
    stages: list[ProcessStage] = Field(min_length=1, max_length=100)
    dependencies: list[ProcessDependency] = Field(default_factory=list, max_length=300)


class ProcessRunsInput(BaseModel):
    """Manual bounded process-history request."""

    limit: int = Field(default=25, ge=1, le=100)


class ProcessStep(BaseModel):
    """Safe orchestration step without arguments, results, or raw errors."""

    run_id: str
    mode: str
    order: int
    stage_id: str
    plan_steps_total: int
    notebook_name: str
    reason: str
    start_at: str
    end_at: str | None = None
    duration_seconds: float | None = None
    status: Literal["RUNNING", "OK", "ERROR", "DRY_RUN"]
    error_type: str | None = None
    updated_at: str


class ProcessRun(BaseModel):
    """Derived state for one orchestration run."""

    run_id: str
    mode: str
    status: Literal["RUNNING", "OK", "ERROR", "DRY_RUN", "INCOMPLETE"]
    steps_total: int
    steps_observed: int
    duration_seconds: float | None
    started_at: str
    ended_at: str | None
    steps: list[ProcessStep]


class ProcessRunsData(BaseModel):
    """Latest bounded process history."""

    runs: list[ProcessRun]
    truncated: bool
