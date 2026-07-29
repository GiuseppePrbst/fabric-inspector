# Roadmap

## Completed

- Increment 1: package, settings, logs, redaction, errors, MCP, tests, and docs.
- Increment 2: safe local OneLake status, listing, metadata, bounded text reads,
  Parquet footer inspection, and Delta transaction-log inspection.
- Local dashboard: loopback health and OneLake metadata explorer.
- Increment 3: `mssql-python`, Microsoft Entra Interactive, AST T-SQL guard,
  SQL catalog/describe/sample/profile/query tools, audit fingerprints, HTTP
  protection, and manual SQL console.
- Metadata audit: enriched latest-only inventory, explicit exact counts and
  freshness, inferred subdomains, hygiene signals, and cache/live labels.
- Increment 4 base: interactive Fabric Core reads, exact workspace allowlist,
  items, and official beta relationships.
- Increment 6 base: DuckDB nodes/edges, bounded upstream/downstream/impact,
  JSON/Mermaid exports, and native SVG panel.
- Process dashboard: explicit bounded manifest, manual safe run history,
  timeline, progress, and native SVG DAG.

## Next

### Increment 5: analyzers

- Analyze synthetic notebook and pipeline definitions.
- Discover process DAGs automatically only after a second concrete process
  demonstrates that explicit manifests no longer suffice.
- Extract SQL lineage with evidence, provenance, confidence, and ambiguity.

### Complete lineage coverage

- Parse authorized view definitions and locally available notebook/pipeline
  files with evidence and ambiguity tracking.
- Add column nodes where bounded catalog retrieval is practical.
- Detect geographic-column candidates and bounded GeoJSON without implicit CRS
  transformation.

Later, add Cytoscape.js and MapLibre GL views over the same services.
