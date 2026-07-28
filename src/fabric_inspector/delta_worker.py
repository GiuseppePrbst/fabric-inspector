"""Isolated Delta metadata reader used to contain native driver failures."""

import json
import sys
from pathlib import Path
from typing import Any

from deltalake import DeltaTable


def inspect(path: Path) -> dict[str, Any]:
    """Return Delta transaction-log metadata without row or file paths."""
    table = DeltaTable(path, skip_stats=True)
    metadata = table.metadata()
    protocol = table.protocol()
    return {
        "version": table.version(),
        "name": metadata.name,
        "description": metadata.description,
        "created_time": metadata.created_time,
        "partition_columns": list(metadata.partition_columns),
        "active_file_count": len(table.file_uris()),
        "min_reader_version": protocol.min_reader_version,
        "min_writer_version": protocol.min_writer_version,
        "reader_features": sorted(str(item) for item in (protocol.reader_features or [])),
        "writer_features": sorted(str(item) for item in (protocol.writer_features or [])),
        "configuration_keys": sorted(str(key) for key in metadata.configuration),
        "schema": [
            {
                "name": field.name,
                "data_type": str(field.type),
                "nullable": field.nullable,
            }
            for field in table.schema().fields
        ],
    }


def main() -> None:
    """Read one path from stdin and emit one safe JSON document."""
    try:
        payload = json.loads(sys.stdin.read())
        path = Path(payload["path"])
        result = {"status": "ok", "data": inspect(path)}
    except Exception:
        result = {"status": "error"}
    sys.stdout.write(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
