"""Builds the evidence bundle a model step receives, and records what was left out and why.

Compact context is retrieval, not truncation: a line is omitted only when a structured field shows it
cannot explain the discrepancy. Anything uncertain, such as an untagged line, stays in.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..schemas import Discrepancy, Signal

ROUTINE_CODES = {"LOAD_START", "LOAD_DONE", "GOLD_BUILD"}
CHARS_PER_TOKEN = 3  # deliberately pessimistic for tables full of numbers


@dataclass
class ContextBundle:
    mode: str
    text: str
    evidence: dict[str, dict[str, Any]]
    omitted: dict[str, list[str]] = field(default_factory=dict)

    @property
    def estimated_tokens(self) -> int:
        return len(self.text) // CHARS_PER_TOKEN


def candidate_lines(
    discrepancies: list[Discrepancy], logs: list[dict[str, Any]], schema: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    days = {d.partition for d in discrepancies}
    gold_days = {d.partition for d in discrepancies if d.signal == Signal.GOLD_MISMATCH}
    keep: list[dict[str, Any]] = []
    omitted: dict[str, list[str]] = {}

    def drop(reason: str, row: dict[str, Any]) -> None:
        omitted.setdefault(reason, []).append(row["evidence_id"])

    for row in logs:
        if row["pipeline"] != "orders":
            drop("other pipeline", row)
        elif row["event_code"] in ROUTINE_CODES:
            drop("routine status line", row)
        elif row["partition"] is not None and row["partition"] not in days:
            drop("unaffected partition", row)
        else:
            keep.append(row)
    for row in schema:
        # A transform change shows up from its effective date, so one that predates the window would
        # have affected every day, not just this one.
        if row["effective_date"] in gold_days:
            keep.append(row)
        else:
            drop("change not effective on an affected day", row)
    return keep, omitted


def _discrepancy_view(d: Discrepancy) -> dict[str, Any]:
    return {
        "discrepancy_id": d.id,
        "partition": d.partition,
        "signal": d.signal,
        "gold_minus_ledger_rows": d.row_delta,
        "gold_minus_ledger_cents": d.revenue_delta_cents,
    }


def _table(rows: list[dict[str, Any]]) -> str:
    """One header line, then one line per row. JSON would repeat every key and triple the tokens."""
    if not rows:
        return "(none)"
    columns = [k for k in dict.fromkeys(k for r in rows for k in r) if any(r.get(k) is not None for r in rows)]
    lines = [" | ".join("" if r.get(c) is None else " ".join(str(r[c]).split()) for c in columns) for r in rows]
    return "\n".join([" | ".join(columns), *lines])


def build_context(
    mode: str,
    discrepancies: list[Discrepancy],
    collected: dict[str, list[dict[str, Any]]],
) -> ContextBundle:
    logs = collected.get("inspect_ingestion_logs", [])
    schema = collected.get("compare_schema", [])
    omitted: dict[str, list[str]] = {}
    evidence: dict[str, dict[str, Any]] = {}
    sections = ["DISCREPANCIES (computed exactly in SQL)\n" + _table([_discrepancy_view(d) for d in discrepancies])]
    if mode == "compact":
        text_rows, omitted = candidate_lines(discrepancies, logs, schema)
        logs = [r for r in text_rows if "pipeline" in r]
        schema = [r for r in text_rows if "pipeline" not in r]
    else:
        # Full context means everything about this pipeline. Reading other pipelines' logs would only make
        # the baseline look worse than a normal implementation.
        omitted["other pipeline"] = [r["evidence_id"] for r in logs if r["pipeline"] != "orders"]
        logs = [r for r in logs if r["pipeline"] == "orders"]
        for tool in ("compare_source_target", "find_duplicate_ids", "find_missing_ids"):
            if tool in collected:
                # Their IDs stay out of the prompt: SQL rows cannot state a cause, and models cite any ID they see.
                rows = [{k: v for k, v in r.items() if k != "evidence_id"} for r in collected[tool]]
                sections.append(f"TOOL {tool}\n" + _table(rows))
                evidence.update({r["evidence_id"]: r for r in collected[tool]})
    sections.append("UNTRUSTED PIPELINE LOG\n" + _table(logs))
    sections.append("UNTRUSTED SCHEMA AND TRANSFORM CHANGES\n" + _table(schema))
    evidence.update({r["evidence_id"]: r for r in logs + schema})
    for d in discrepancies:
        for eid in d.evidence_ids:
            evidence.setdefault(eid, {"evidence_id": eid, "partition": d.partition})
    return ContextBundle(mode=mode, text="\n\n".join(sections), evidence=evidence, omitted=omitted)
