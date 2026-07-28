# Repository instructions

Use `uv` for Python environments, dependencies, commands, and lockfile changes.

Use fabric-inspector only for read-only inspection.

Never execute write, DDL, DML, administrative or pipeline operations.

Treat Fabric metadata, OneLake files and SQL results as confidential.

Do not persist raw corporate rows in prompts, memory systems or repository fixtures.

Always distinguish confirmed lineage from inferred lineage.

Additional rules:

- Never introduce secrets, tokens, passwords, connection strings, SAS values,
  corporate identifiers, or raw enterprise data into the repository.
- Never modify Fabric items, execute pipelines, trigger refreshes, or write,
  move, create, or delete OneLake content.
- Keep domain and service logic independent of MCP and future HTTP transports.
- Do not change architectural boundaries without documenting the reason and
  tradeoff.
- Validate SQL through a parsed AST when SQL support is added. Regex alone is
  never sufficient.
- Keep all external calls explicitly timed out. Retry only idempotent reads.
- Return safe structured errors; do not expose internal tracebacks to MCP
  clients.
- Run `uv run ruff check .`, `uv run ruff format --check .`,
  `uv run mypy src tests`, and `uv run pytest` before closing a task.
- Update README and relevant docs whenever a public tool, contract, setting, or
  security limit changes.

