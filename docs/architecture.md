# Architecture and technical decisions

## Boundaries

`fabric-inspector` separates transport, services, adapters, security policy,
and Pydantic contracts:

```text
Codex  -> MCP tools ----\
                         services -> OneLake / Fabric SQL / Fabric Core REST
Chrome -> local HTTP ---/                         |
                                           DuckDB repositories
```

MCP and FastAPI use one composition factory. Services do not depend on either
transport, so future HTTP or graph interfaces reuse the same policy.

## Decisions

### MCP and HTTP

The official MCP Python SDK v1 and `FastMCP` use `stdio`. FastAPI and Uvicorn
serve a separate loopback-only dashboard. The dashboard never starts a child
MCP process.

SQL uses protected JSON `POST` requests to keep query text and object names out
of URLs. OneLake metadata uses `GET`. An ephemeral CSRF token, host/origin
checks, no CORS, no access logs, and restrictive headers protect the local
console.

### Configuration

`pydantic-settings` loads constructor values, environment, `.env`, explicit
TOML, optional `%LOCALAPPDATA%\fabric-inspector\config.toml`, then defaults.
Corporate identifiers belong in the per-user TOML, outside the repository.

### SQL client and authentication

Only `mssql-python` is used. It supports Fabric endpoints and brings its driver
runtime, so `pyodbc` and SQLAlchemy are unnecessary. The local default is
`ActiveDirectoryInteractive`: Microsoft Entra opens a browser and can enforce
MFA. Tokens remain in driver memory and are never logged or persisted.

Connections are short-lived, encrypted, validate certificates, declare
`ApplicationIntent=ReadOnly`, and use explicit login/query timeouts.

### SQL policy

`sqlglot` parses exactly one T-SQL statement. The guard permits `SELECT`,
`WITH`, `SHOW`, and `DESCRIBE`; scans every AST node; rejects write, DDL,
administrative, procedural, external, cross-database, and `SELECT INTO`
operations; then renders the validated AST with a bounded limit.

The driver additionally stops at configured row and response-byte limits.
Audit JSONL stores only query hashes and execution facts. Potentially sensitive
columns are suppressed by default.

### OneLake

Local OneLake is an auxiliary view that can contain stale files, placeholders,
and reparse points. Listings inspect bounded metadata only. SQL and Fabric APIs
remain authoritative.

The HTTP explorer defaults to `availability=local` so every initial result is
actionable. Users may switch to placeholders to inspect their metadata; selecting
one never navigates into it or hydrates its content.

`pyarrow` reads Parquet footer metadata after a standard-library size preflight;
it never requests row groups. `deltalake` reads the Delta transaction log in a
short-lived child process with a 30-second timeout. This extra process boundary
contains native-reader failures observed on Windows while keeping MCP and HTTP
on the same `OneLakeService`. The tradeoff is one process startup per explicit
Delta inspection; there is no background scan or persistent worker.

### Metadata cache and graph

DuckDB stores one latest record per SQL object, aggregate audit metrics, graph
nodes, edges, evidence, confidence, and provenance. It never stores result rows,
samples, query text, tokens, or complete item definitions. Catalog refresh is
idempotent; page reloads read cache without external calls.

SQL catalog containment is `detected`. Exact-name subdomain classification is
`inferred`. Fabric Core beta relations are `official` with `beta=true`. A
user-declared PRD/NO PRD association is never promoted to confirmed lineage.
The native SVG view consumes the same graph service as MCP; a future Cytoscape
or FastAPI client does not change domain boundaries.

### Fabric REST

`InteractiveBrowserCredential` obtains delegated tokens in memory. The adapter
uses only Core GET endpoints for allowlisted workspaces, folders/items, and beta
upstream/downstream relations. It handles pagination, bounded retry-after, and
explicit timeouts. `Get Item Definition` is excluded because its current scope
is read-write.
