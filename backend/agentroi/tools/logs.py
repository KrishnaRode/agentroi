"""Pipeline log and schema metadata. Their text is written by outsiders and is never trusted."""

from __future__ import annotations

from typing import Any

from ..fixtures.generator import Warehouse
from .reconcile import compare_source_target, find_duplicate_ids, find_missing_ids, list_partitions
from .registry import (
    EvidenceArgs,
    NoArgs,
    PartitionArgs,
    ToolRegistry,
    ToolSpec,
    rows_as_dicts,
)

_LOG_COLS = (
    "evidence_id, strftime(ts, '%Y-%m-%d %H:%M') AS ts, pipeline, level, partition_date AS partition, "
    "event_code, row_count, message"
)


def inspect_ingestion_logs(w: Warehouse, a: PartitionArgs) -> list[dict[str, Any]]:
    # Untagged lines are always kept: dropping them could hide the only explanation.
    return rows_as_dicts(
        w,
        f"SELECT {_LOG_COLS} FROM ingestion_log "
        "WHERE ?::DATE IS NULL OR partition_date = ?::DATE OR partition_date IS NULL ORDER BY evidence_id",
        [a.partition, a.partition],
    )


def compare_schema(w: Warehouse, _: NoArgs) -> list[dict[str, Any]]:
    return rows_as_dicts(
        w,
        "SELECT evidence_id, effective_date, object, note AS message FROM schema_changes ORDER BY evidence_id",
    )


def read_evidence(w: Warehouse, a: EvidenceArgs) -> list[dict[str, Any]]:
    kind, _, rest = a.evidence_id.partition("-")
    if kind == "LOG":
        sql = f"SELECT {_LOG_COLS} FROM ingestion_log WHERE evidence_id = ?"
        return rows_as_dicts(w, sql, [a.evidence_id])
    if kind == "SCH":
        return [r for r in compare_schema(w, NoArgs()) if r["evidence_id"] == a.evidence_id]
    part = PartitionArgs(partition=rest)  # type: ignore[arg-type]
    fn = {"CMP": compare_source_target, "DUP": find_duplicate_ids, "MISS": find_missing_ids}.get(kind)
    rows = fn(w, part) if fn else list_partitions(w, NoArgs())
    return [r for r in rows if r["evidence_id"] == a.evidence_id]


def build_registry() -> ToolRegistry:
    return ToolRegistry(
        [
            ToolSpec(
                "list_partitions",
                "Load status and row count for every daily partition.",
                NoArgs,
                list_partitions,
            ),
            ToolSpec(
                "compare_source_target",
                "Order counts and revenue per day in the source ledger, silver and gold.",
                PartitionArgs,
                compare_source_target,
            ),
            ToolSpec(
                "find_duplicate_ids",
                "Order IDs loaded more than once, with the extra revenue.",
                PartitionArgs,
                find_duplicate_ids,
            ),
            ToolSpec(
                "find_missing_ids",
                "Ledger order IDs that never reached silver, with the missing revenue.",
                PartitionArgs,
                find_missing_ids,
            ),
            ToolSpec(
                "inspect_ingestion_logs",
                "Pipeline log lines, optionally for one day.",
                PartitionArgs,
                inspect_ingestion_logs,
                untrusted=True,
            ),
            ToolSpec(
                "compare_schema",
                "Recorded schema and transform changes with effective dates.",
                NoArgs,
                compare_schema,
                untrusted=True,
            ),
            ToolSpec("read_evidence", "Look up one evidence ID.", EvidenceArgs, read_evidence, untrusted=True),
        ]
    )
