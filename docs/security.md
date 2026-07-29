# Security policy

## Read-only invariant

The project never writes OneLake, modifies Fabric items, runs pipelines,
refreshes data, executes administrative SQL, or persists access tokens. SQL
must pass the AST policy before the adapter receives it.

## SQL controls

- Parse T-SQL with `sqlglot`; regex is never the security boundary.
- Accept one `SELECT`, `WITH`, `SHOW`, or `DESCRIBE` statement.
- Reject DDL, DML, procedures, transactions, `SELECT INTO`, administrative
  commands, external reads, dynamic limits, and cross-database references.
- Execute the rendered validated AST, not partially inspected input.
- Default limits: 1,000 rows, 2 MiB, 30 seconds, 50,000 characters, and 20
  referenced objects.
- Encrypt connections, validate certificates, and set
  `ApplicationIntent=ReadOnly`.
- Suppress likely sensitive columns unless local configuration explicitly
  permits them and the request opts in.
- Write query hash, outcome, duration, row count, and correlation ID to local
  audit JSONL. Never write SQL, values, identities, tokens, or object names.

Exact counts and maximum freshness values can scan a table and therefore
require an explicit `Auditar tabla` action. A suggested temporal column is
never selected implicitly. Profiles otherwise use bounded samples.

## Metadata cache and lineage

- Persist latest metadata and aggregate metrics only; never raw rows or SQL.
- Label every inventory record `live`, `cache`, or `unknown` with observation
  time.
- Treat hygiene signals as review evidence, never deletion authorization.
- Keep lineage provenance as `official`, `declared`, `detected`, or `inferred`.
- Mark Fabric beta relations in metadata; never present inference as confirmed.
- Request only delegated read scopes and retain tokens in process memory.
- Exclude Get Item Definition while it requires `Item.ReadWrite.All`.
- Local lineage scans inspect at most 200 `.sql` files, depth 3 and 256 KiB
  each; content is parsed in memory and never persisted.

## OneLake controls

- Accept relative paths only below the configured root.
- Reject traversal, absolute paths, symlinks, and junctions.
- Default to non-recursive listing; cap depth at 3 and results at 200.
- Filter availability before applying the result limit; the dashboard defaults
  to local entries and exposes placeholders as metadata-only selections.
- Refuse known offline placeholders and large or unsupported reads.
- Inspect Parquet through its bounded footer only; never request a row group.
- Inspect Delta through a fully local transaction log capped at 10,000 entries.
  A 30-second child process contains native-reader failure and returns no paths
  or row values.
- Never write, move, create, hydrate intentionally, or delete sync content.

## Dashboard controls

- Bind only to `127.0.0.1`; host is not configurable.
- Disable CORS, OpenAPI, access logs, cookies, analytics, external assets, and
  browser persistence.
- Require same-origin JSON, a valid host, and an ephemeral CSRF token for all
  API POST requests.
- Use `Cache-Control: no-store`, restrictive CSP,
  `Referrer-Policy: no-referrer`, and `X-Content-Type-Options: nosniff`.
- Never query SQL automatically. Microsoft Entra login can open only after an
  explicit Warehouse or query action.
- Validate process manifests as local JSON capped at 1 MiB; never open their
  referenced notebooks. A manual process refresh selects at most 500 safe step
  rows and returns at most 25 runs.
- Never select or return process arguments, child results, or raw error
  messages.
- Keep query text and rows in the DOM only; reload clears them.
- Omit server, database, tenant, user, absolute OneLake root, and credentials
  from HTTP responses.

## Redaction and errors

Logs recursively redact tokens, passwords, client secrets, keys, SAS values,
connection strings, authorization headers, emails, and configured identifiers.
Clients receive safe codes, messages, and correlation IDs, never tracebacks.
All repository fixtures are synthetic.
