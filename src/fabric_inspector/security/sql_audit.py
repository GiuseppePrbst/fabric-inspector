"""Minimal local audit trail that never stores SQL text or result values."""

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from fabric_inspector.errors import CapabilityUnavailableError


@dataclass(frozen=True)
class SqlAuditEvent:
    """Non-sensitive facts about one SQL validation or execution."""

    correlation_id: str
    query_fingerprint: str
    operation: str
    outcome: str
    duration_ms: float
    row_count: int
    truncated: bool


class SqlAuditWriter:
    """Append non-sensitive SQL audit events to a local JSONL file."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()

    def append(self, event: SqlAuditEvent) -> None:
        """Persist one event, failing closed if local audit is unavailable."""
        payload = {
            "timestamp": datetime.now(tz=UTC).isoformat(),
            **asdict(event),
        }
        try:
            with self._lock:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(payload, separators=(",", ":"), sort_keys=True))
                    handle.write("\n")
        except OSError as exc:
            raise CapabilityUnavailableError("Local SQL audit log is unavailable") from exc
