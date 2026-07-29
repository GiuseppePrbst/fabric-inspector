"""Read-only process definition and manually requested run history."""

from collections import defaultdict
from typing import Any, Literal, cast

from pydantic import ValidationError

from fabric_inspector.errors import CapabilityUnavailableError, ConfigurationError
from fabric_inspector.models import (
    ProcessDefinition,
    ProcessRun,
    ProcessRunsData,
    ProcessRunsInput,
    ProcessStep,
    SqlQueryInput,
)
from fabric_inspector.services.sql import SqlService
from fabric_inspector.settings import Settings

MAX_MANIFEST_BYTES = 1_048_576
MAX_RUNS = 25
MAX_STEPS = 500


class ProcessService:
    """Load one explicit DAG and read its safe orchestration telemetry."""

    def __init__(self, settings: Settings, sql: SqlService) -> None:
        self._settings = settings
        self._sql = sql

    def definition(self) -> ProcessDefinition:
        """Validate the configured local JSON manifest."""
        path = self._settings.process_manifest_path
        if path is None:
            raise CapabilityUnavailableError("Process manifest is not configured")
        if path.suffix.casefold() != ".json" or not path.is_file():
            raise CapabilityUnavailableError("Process manifest is unavailable")
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            raise ConfigurationError("Process manifest exceeds the 1 MiB limit")
        try:
            definition = ProcessDefinition.model_validate_json(path.read_bytes())
        except (OSError, ValidationError, ValueError):
            raise ConfigurationError("Process manifest is invalid") from None
        stage_ids = {stage.id for stage in definition.stages}
        if len(stage_ids) != len(definition.stages) or any(
            edge.source not in stage_ids or edge.target not in stage_ids
            for edge in definition.dependencies
        ):
            raise ConfigurationError("Process manifest graph is invalid")
        return definition

    def runs(self, request: ProcessRunsInput) -> ProcessRunsData:
        """Query safe log columns only after an explicit request."""
        table = self._settings.process_log_table
        if table is None:
            raise CapabilityUnavailableError("Process log is not configured")
        # ponytail: explicit manifest; add an AST analyzer when a second process needs discovery.
        query = f"""
            SELECT TOP {MAX_STEPS}
                run_id, modo, orden, stage_id, plan_steps_total, notebook_name,
                reason, start_ts, end_ts, duration_sec, status, error_type, updated_at
            FROM {table}
            ORDER BY updated_at DESC, run_id DESC, orden ASC
        """
        result = self._sql.query(SqlQueryInput(query=query, max_rows=MAX_STEPS))
        rows = [dict(zip(result.columns, row, strict=True)) for row in result.rows]
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            grouped[str(row["run_id"])].append(row)

        runs = [self._build_run(items) for items in grouped.values()]
        runs.sort(key=lambda item: item.started_at, reverse=True)
        bounded = min(request.limit, MAX_RUNS)
        return ProcessRunsData(
            runs=runs[:bounded],
            truncated=result.truncated or len(runs) > bounded,
        )

    @staticmethod
    def _build_run(rows: list[dict[str, Any]]) -> ProcessRun:
        steps = [
            ProcessStep(
                run_id=str(row["run_id"]),
                mode=str(row["modo"]),
                order=int(row["orden"]),
                stage_id=str(row["stage_id"]),
                plan_steps_total=int(row["plan_steps_total"]),
                notebook_name=str(row["notebook_name"]),
                reason=str(row["reason"]),
                start_at=str(row["start_ts"]),
                end_at=str(row["end_ts"]) if row["end_ts"] is not None else None,
                duration_seconds=(
                    float(row["duration_sec"]) if row["duration_sec"] is not None else None
                ),
                status=cast(
                    Literal["RUNNING", "OK", "ERROR", "DRY_RUN"],
                    str(row["status"]),
                ),
                error_type=str(row["error_type"]) if row["error_type"] is not None else None,
                updated_at=str(row["updated_at"]),
            )
            for row in sorted(rows, key=lambda item: int(item["orden"]))
        ]
        total = max(step.plan_steps_total for step in steps)
        statuses = {step.status for step in steps}
        if "ERROR" in statuses:
            status: Literal["RUNNING", "OK", "ERROR", "DRY_RUN", "INCOMPLETE"] = "ERROR"
        elif "RUNNING" in statuses:
            status = "RUNNING"
        elif len(steps) < total:
            status = "INCOMPLETE"
        elif statuses == {"OK"}:
            status = "OK"
        elif statuses == {"DRY_RUN"}:
            status = "DRY_RUN"
        else:
            status = "INCOMPLETE"
        durations = [step.duration_seconds for step in steps if step.duration_seconds is not None]
        ended = [step.end_at for step in steps if step.end_at]
        return ProcessRun(
            run_id=steps[0].run_id,
            mode=steps[0].mode,
            status=status,
            steps_total=total,
            steps_observed=len(steps),
            duration_seconds=sum(durations) if durations else None,
            started_at=min(step.start_at for step in steps),
            ended_at=max(ended) if len(ended) == len(steps) else None,
            steps=steps,
        )
