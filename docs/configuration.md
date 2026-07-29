# Configuration

Load order:

1. Constructor values used by tests or embedding.
2. Process environment.
3. Local `.env`.
4. TOML named by `FABRIC_INSPECTOR_CONFIG_FILE`.
5. `%LOCALAPPDATA%\fabric-inspector\config.toml`, when no explicit TOML exists.
6. Defaults.

Keep populated production configuration outside the repository. The per-user
TOML may contain endpoint and path identifiers but must not contain passwords,
client secrets, connection strings, or tokens.

| Variable | Default | Purpose |
|---|---:|---|
| `FABRIC_INSPECTOR_ENV` | `development` | Environment label. |
| `FABRIC_TENANT_ID` | unset | Optional tenant restriction for browser login. |
| `FABRIC_CLIENT_ID` | unset | Optional public-client application ID. |
| `FABRIC_WORKSPACE_ALLOWLIST` | unset | Comma-separated internal workspace IDs. |
| `FABRIC_WORKSPACE_NAME_ALLOWLIST` | unset | Comma-separated exact workspace names. |
| `FABRIC_REST_TIMEOUT_SECONDS` | `30` | Fabric Core GET timeout. |
| `FABRIC_SQL_SERVER` | unset | Fabric Warehouse or SQL endpoint host. |
| `FABRIC_SQL_DATABASE` | unset | Warehouse/database name. |
| `FABRIC_SQL_AUTH_MODE` | `interactive` | Entra mode. |
| `FABRIC_SQL_MAX_ROWS` | `1000` | Returned-row ceiling. |
| `FABRIC_SQL_TIMEOUT_SECONDS` | `30` | Login and statement timeout. |
| `FABRIC_SQL_MAX_RESPONSE_BYTES` | `2097152` | Serialized result ceiling. |
| `FABRIC_SQL_MAX_QUERY_CHARACTERS` | `50000` | Query-text ceiling. |
| `FABRIC_SQL_MAX_REFERENCED_OBJECTS` | `20` | Object-reference ceiling. |
| `FABRIC_SQL_ALLOW_SENSITIVE_OUTPUT` | `false` | Permit explicit sensitive output opt-in. |
| `FABRIC_SQL_AUDIT_PATH` | `.data/sql-audit.jsonl` | Hash-only local audit. |
| `FABRIC_SQL_CONNECTION_ALIAS` | `Warehouse productivo` | Safe UI label. |
| `FABRIC_SQL_ENVIRONMENT_LABEL` | `PRD` | SQL environment label. |
| `ONELAKE_LOCAL_PATH_WINDOWS` | detected | Confined Windows root. |
| `ONELAKE_LOCAL_PATH_WSL` | detected | Confined WSL root. |
| `ONELAKE_ENVIRONMENT_LABEL` | `NO PRD` | OneLake environment label. |
| `FABRIC_INSPECTOR_SOURCES_LINKED` | `false` | Show declared association warning. |
| `FABRIC_INSPECTOR_WEB_PORT` | `8765` | Loopback dashboard port. |
| `FABRIC_INSPECTOR_PROCESS_MANIFEST_PATH` | unset | Local bounded JSON process manifest. |
| `FABRIC_INSPECTOR_PROCESS_LOG_TABLE` | unset | Schema-qualified read-only orchestration log. |
| `FABRIC_INSPECTOR_DB_PATH` | `.data/fabric-inspector.duckdb` | Latest metadata and graph cache. |
| `FABRIC_INSPECTOR_ONELAKE_MAX_RESULTS` | `200` | Listing result ceiling. |
| `FABRIC_INSPECTOR_ONELAKE_MAX_DEPTH` | `3` | Recursive listing depth ceiling. |
| `FABRIC_INSPECTOR_ONELAKE_TEXT_MAX_BYTES` | `262144` | Text-read byte ceiling. |
| `FABRIC_INSPECTOR_ONELAKE_PARQUET_MAX_FOOTER_BYTES` | `16777216` | Parquet footer ceiling. |
| `FABRIC_INSPECTOR_ONELAKE_DELTA_MAX_LOG_ENTRIES` | `10000` | Delta log entry ceiling. |

Authentication modes are `interactive`, `azure_cli`, `device_code`,
`default_azure_credential`, and `service_principal`. Service principal is
validated as configuration but deliberately unavailable for SQL execution in
this increment. `interactive` opens Microsoft Entra in a browser when a manual
SQL action requires authentication.

The application starts with SQL unconfigured and reports the capability as
unavailable. It never pretends a connection succeeded.

Fabric REST uses an interactive browser only after an explicit scan or MCP
call. Configure at least one exact workspace name or ID. If tenant consent is
blocked, SQL, OneLake, and cached inventory remain available.

The process view is exposed only when both process settings are configured.
Safe configuration reports one combined boolean only; it never returns the path or table.
History also requires SQL configuration and a manual dashboard action.
