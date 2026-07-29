"""Process service tests with synthetic manifests and telemetry."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fabric_inspector.errors import CapabilityUnavailableError, ConfigurationError
from fabric_inspector.models import ProcessRunsInput, SqlQueryResult
from fabric_inspector.services.process import ProcessService
from fabric_inspector.settings import Settings


class FakeSql:
    def __init__(self, rows: list[list[Any]] | None = None) -> None:
        self.queries: list[str] = []
        self.rows = rows or []

    def query(self, request: Any) -> SqlQueryResult:
        self.queries.append(request.query)
        return SqlQueryResult(
            columns=[
                "run_id",
                "modo",
                "orden",
                "stage_id",
                "plan_steps_total",
                "notebook_name",
                "reason",
                "start_ts",
                "end_ts",
                "duration_sec",
                "status",
                "error_type",
                "updated_at",
            ],
            rows=self.rows,
            row_count=len(self.rows),
            truncated=False,
            elapsed_ms=1,
            response_bytes=1,
            query_fingerprint="synthetic",
        )


def write_manifest(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "process_id": "synthetic",
                "name": "Synthetic",
                "entrypoint": "00",
                "stages": [
                    {
                        "id": "one",
                        "label": "One",
                        "notebook": "01",
                        "kind": "automatic",
                        "inputs": [],
                        "outputs": ["dbo.output"],
                        "warnings": [],
                    },
                ],
                "dependencies": [],
            }
        ),
        encoding="utf-8",
    )


def test_manifest_valid_invalid_missing_and_oversized(tmp_path: Path) -> None:
    manifest = tmp_path / "process.json"
    write_manifest(manifest)
    sql = FakeSql()
    service = ProcessService(Settings(process_manifest_path=manifest), sql)  # type: ignore[arg-type]
    assert service.definition().stages[0].id == "one"
    assert sql.queries == []
    manifest.write_text("{", encoding="utf-8")
    with pytest.raises(ConfigurationError):
        service.definition()
    with pytest.raises(CapabilityUnavailableError):
        ProcessService(Settings(), FakeSql()).definition()  # type: ignore[arg-type]
    manifest.write_bytes(b"x" * 1_048_577)
    with pytest.raises(ConfigurationError):
        service.definition()


def test_runs_are_bounded_derived_and_exclude_sensitive_columns() -> None:
    rows = [
        [
            "run-ok",
            "AUTO",
            1,
            "one",
            2,
            "01",
            "safe",
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:00:01Z",
            1.0,
            "OK",
            None,
            "2026-01-01T00:00:01Z",
        ],
        [
            "run-ok",
            "AUTO",
            2,
            "two",
            2,
            "02",
            "safe",
            "2026-01-01T00:00:01Z",
            "2026-01-01T00:00:03Z",
            2.0,
            "OK",
            None,
            "2026-01-01T00:00:03Z",
        ],
        [
            "run-incomplete",
            "AUTO",
            1,
            "one",
            2,
            "01",
            "safe",
            "2025-01-01T00:00:00Z",
            "2025-01-01T00:00:01Z",
            1.0,
            "OK",
            None,
            "2025-01-01T00:00:01Z",
        ],
    ]
    sql = FakeSql(rows)
    service = ProcessService(Settings(process_log_table="dbo.process_log"), sql)  # type: ignore[arg-type]
    data = service.runs(ProcessRunsInput(limit=100))
    assert [run.status for run in data.runs] == ["OK", "INCOMPLETE"]
    assert data.runs[0].duration_seconds == 3
    query = sql.queries[0].casefold()
    assert all(name not in query for name in ("arguments_json", "error_message", " result"))
    with pytest.raises(ValidationError):
        ProcessRunsInput(limit=101)


def test_runs_require_log_configuration() -> None:
    with pytest.raises(CapabilityUnavailableError):
        ProcessService(Settings(), FakeSql()).runs(ProcessRunsInput())  # type: ignore[arg-type]


def test_dry_run_steps_are_visible_and_ordered() -> None:
    rows = [
        [
            "dry",
            "AUTO",
            order,
            stage,
            2,
            stage,
            "safe",
            f"2026-01-01T00:00:0{order}Z",
            f"2026-01-01T00:00:0{order}Z",
            0.0,
            "DRY_RUN",
            None,
            f"2026-01-01T00:00:0{order}Z",
        ]
        for order, stage in ((2, "two"), (1, "one"))
    ]
    service = ProcessService(
        Settings(process_log_table="dbo.process_log"),
        FakeSql(rows),  # type: ignore[arg-type]
    )
    run = service.runs(ProcessRunsInput()).runs[0]
    assert run.status == "DRY_RUN"
    assert [step.order for step in run.steps] == [1, 2]


@pytest.mark.parametrize(
    ("step_status", "total", "expected"),
    [
        ("RUNNING", 1, "RUNNING"),
        ("ERROR", 1, "ERROR"),
        ("DRY_RUN", 1, "DRY_RUN"),
        ("OK", 2, "INCOMPLETE"),
    ],
)
def test_run_status_derivation(step_status: str, total: int, expected: str) -> None:
    sql = FakeSql(
        [
            [
                "run",
                "AUTO",
                1,
                "one",
                total,
                "01",
                "safe",
                "2026-01-01T00:00:00Z",
                None if step_status == "RUNNING" else "2026-01-01T00:00:01Z",
                None if step_status == "RUNNING" else 1.0,
                step_status,
                "SyntheticError" if step_status == "ERROR" else None,
                "2026-01-01T00:00:01Z",
            ]
        ]
    )
    service = ProcessService(Settings(process_log_table="dbo.process_log"), sql)  # type: ignore[arg-type]
    assert service.runs(ProcessRunsInput()).runs[0].status == expected
