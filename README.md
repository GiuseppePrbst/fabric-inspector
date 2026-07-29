# fabric-inspector

Local, read-only inspection of Microsoft Fabric from Codex over MCP, with a
separate localhost dashboard. The server starts without Fabric connectivity
and reports unavailable capabilities explicitly.

## Implemented

- Health, safe configuration, structured errors, JSON logs, and redaction.
- Safe local OneLake status, bounded listing, metadata, explicit small UTF-8
  reads, Parquet footers, and Delta transaction logs.
- Fabric Warehouse and SQL Analytics Endpoint access with `mssql-python` and
  Microsoft Entra Interactive authentication.
- AST-validated T-SQL with `sqlglot`, one statement, read-only roots, bounded
  rows/bytes/time/objects, sensitive-column suppression, and hash-only audit.
- SQL schemas, tables, views, columns, samples, profiles, validation, and query.
- Auditable inventory with catalog dates, column counts, inferred subdomain,
  aggregate row/freshness measurements, hygiene signals, and live/cache labels.
- DuckDB latest-only metadata cache and cycle-safe technical graph. Raw rows,
  samples, SQL, tokens, and definitions are never cached.
- Read-only Fabric Core REST discovery using browser-based Microsoft Entra
  authentication and exact workspace allowlists.
- Bounded AST extraction from authorized SQL view definitions and locally
  available `.sql` files; placeholders and oversized files are skipped.
- Local dashboard with bidirectional inventory sorting, filters, explicit
  per-table audit, native SVG lineage, SQL console, and an actionable OneLake
  explorer that defaults to locally available entries.
- Optional process view from a bounded explicit JSON manifest, with manually
  requested safe orchestration history and a native SVG DAG.

Not yet implemented: notebook/pipeline analyzers, geographic previews, and
full SQL-view lineage extraction.

## Architecture

```text
Codex  -> MCP tools ----\
                         shared services -> OneLake / SQL / Fabric REST
Chrome -> local HTTP ---/                       |
                                          DuckDB metadata + graph
```

MCP and HTTP contain transport concerns only. Policy and business behavior
live in shared services. See [architecture](docs/architecture.md) and
[security](docs/security.md).

## Install

Requirements: Windows or Linux, Python 3.12+, and `uv`.

```powershell
uv sync
```

No Node.js or Azure CLI is required. The SQL dependency installs its driver
runtime. A real SQL action requires an authorized Microsoft Entra identity.

## Configure

Use environment variables, `.env`, an explicit TOML, or the automatic
per-user file:

```text
%LOCALAPPDATA%\fabric-inspector\config.toml
```

Production endpoint names and local corporate paths belong in that per-user
file, not in Git. A safe template is available at
[config/example.toml](config/example.toml). Full settings and precedence are
in [configuration](docs/configuration.md).

Minimum SQL settings:

```toml
sql_server = "<fabric-host>"
sql_database = "<warehouse-or-database>"
sql_auth_mode = "interactive"
onelake_local_path_windows = 'C:\Users\<user>\OneLake - Microsoft\<workspace>'
workspace_name_allowlist = "<exact-workspace-name>"
process_manifest_path = "C:/path/to/process.json"
process_log_table = "schema.orchestrator_log"
```

No password or token is configured. Microsoft Entra can open a browser and
request MFA after an explicit SQL action.

## Run

MCP over `stdio`:

```powershell
uv run python -m fabric_inspector
```

Local dashboard:

```powershell
uv run fabric-inspector-dashboard
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Local health refreshes
every 30 seconds. Warehouse checks and queries are manual only.

Codex registration for Windows and WSL is documented in
[Codex setup](docs/codex-setup.md).

## MCP tools

| Area | Tools |
|---|---|
| System | `system_health`, `config_show_safe`, `connections_list` |
| OneLake | `onelake_status`, `onelake_list`, `onelake_file_info`, `onelake_read_text`, `onelake_inspect_parquet`, `onelake_inspect_delta` |
| SQL catalog | `sql_list_connections`, `sql_list_schemas`, `sql_list_tables`, `sql_list_views`, `sql_describe_object` |
| SQL data | `sql_sample_table`, `sql_profile_table`, `sql_audit_table`, `sql_query_readonly`, `sql_validate_query` |
| Fabric | `fabric_list_workspaces`, `fabric_list_items`, `fabric_get_item`, `fabric_search_items` |
| Graph | `graph_scan_workspace`, `graph_search_nodes`, `graph_get_upstream`, `graph_get_downstream`, `graph_get_impact`, `graph_export_json`, `graph_export_mermaid` |

`fabric_get_item_definition` is deliberately absent: the Fabric endpoint
currently requires a read-write scope, which conflicts with least privilege.

Validate without connecting:

```json
{
  "name": "sql_validate_query",
  "arguments": {
    "request": {
      "query": "WITH x AS (SELECT 1 AS id) SELECT * FROM x",
      "max_rows": 1000
    }
  }
}
```

List OneLake metadata:

```json
{
  "name": "onelake_list",
  "arguments": {
    "request": {
      "path": "",
      "recursive": false,
      "max_depth": 0,
      "max_results": 50,
      "extensions": [".sql", ".py"]
    }
  }
}
```

## Local HTTP

OneLake listing uses `GET`. Format inspection and SQL use same-origin JSON
`POST` so inspected paths, query text, and object names do not enter URLs:

- `GET /api/session`
- `GET /api/dashboard`
- `GET /api/process/definition`
- `POST /api/process/runs`
- `GET /api/onelake/list` (optional `availability=local|placeholder|unknown`)
- `GET /api/onelake/info`
- `POST /api/onelake/inspect-parquet`
- `POST /api/onelake/inspect-delta`
- `POST /api/sql/health`
- `POST /api/sql/catalog`
- `POST /api/sql/describe`
- `POST /api/sql/sample`
- `POST /api/sql/profile`
- `POST /api/sql/audit-table`
- `POST /api/sql/validate`
- `POST /api/sql/query`
- `POST /api/fabric/scan`
- `POST /api/graph/search`
- `POST /api/graph/neighborhood`
- `POST /api/graph/export`

All API POSTs require an ephemeral CSRF token. The dashboard uses no CORS, cookies,
local storage, analytics, external assets, or access logs.

Process definition reads local JSON only. Process history is never loaded when
the page opens; `Actualizar proceso` performs the bounded SQL read.

## Security and limitations

- Only one parsed `SELECT`, `WITH`, `SHOW`, or `DESCRIBE` is accepted.
- DDL, DML, procedures, transactions, `SELECT INTO`, administrative commands,
  external reads, and cross-database references are rejected.
- Defaults: 1,000 rows, 2 MiB, 30 seconds, 50,000 query characters, and 20
  referenced objects.
- Samples exclude likely sensitive columns. Sensitive output requires both
  local configuration and explicit request opt-in.
- Audit stores query fingerprints and execution facts, never SQL, identifiers,
  credentials, or values.
- OneLake stays confined to its configured root and rejects traversal, links,
  junctions, unsupported files, known placeholders, and oversized reads.
- Parquet reads only a footer capped at 16 MiB. Delta reads only a fully local,
  bounded transaction log in an isolated 30-second worker; neither reads rows.
- A declared PRD/NO PRD link is shown as a warning and never treated as
  confirmed lineage.
- Hygiene signals are review evidence only. They never authorize deletion.
- Fabric beta upstream/downstream relationships are stored as `official` with
  `beta=true`; inferred subdomains remain explicitly `inferred`.
- No data is sent to external services by the project.

## Development

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest
```

All fixtures are synthetic. Tests never inspect the configured corporate
Warehouse or OneLake root. See [roadmap](docs/roadmap.md) for the next
increments.
