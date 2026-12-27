"""Gates that run in production. They never see reference answers, so passing them means
"well-formed, supported and not contradicted", not "correct"."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ..schemas import (
    CAUSE_ACTION,
    MEANING_CAUSE,
    SIGNAL_CAUSES,
    Action,
    Cause,
    CauseFinding,
    CheckResult,
    DiagnosisOutput,
    Discrepancy,
    LineMeaning,
    Reason,
    Signal,
    Validation,
)

T = TypeVar("T", bound=BaseModel)
_COUNT = re.compile(r"\b(\d[\d,]*)\s+(?:rows|orders|records|lines|transactions|entries)\b", re.I)
_MONTH = "(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
_DATES = re.compile(rf"\d{{4}}-\d\d-\d\d|{_MONTH} \d\d?\b|\b\d\d? {_MONTH}")
TEXT_SIGNALS = {Signal.ROWS_MISSING, Signal.GOLD_MISMATCH}


def parse_output(text: str, schema: type[T]) -> tuple[T | None, CheckResult]:
    """Strict parse: extra or invalid fields are a failure and are never coerced into shape."""
    raw = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.S)
    if fenced:
        raw = fenced.group(1)
    try:
        return schema.model_validate(json.loads(raw)), CheckResult(name="schema", passed=True)
    except json.JSONDecodeError as e:
        detail = f"not valid JSON: {e.msg}"
    except ValidationError as e:
        err = e.errors()[0]
        detail = f"{'.'.join(map(str, err['loc']))}: {err['msg']}"
    return None, CheckResult(name="schema", passed=False, reason=Reason.INVALID_SCHEMA, detail=detail)


@dataclass
class Derived:
    """A cause derived in code from a model's readings."""

    cause: Cause
    evidence_ids: list[str]
    note: str


def stated_counts(message: str) -> list[int]:
    """Row counts in free text. Dates go first: '2026-03-19 records' is not nineteen records."""
    return [int(n.replace(",", "")) for n in _COUNT.findall(_DATES.sub(" ", message))]


def validate_readings(
    output: DiagnosisOutput,
    discrepancies: list[Discrepancy],
    evidence: dict[str, dict[str, Any]],
    candidate_ids: set[str],
) -> tuple[Validation, dict[str, Derived]]:
    """Checks the readings and derives one cause per discrepancy.

    Returns the overall verdict and the discrepancies that individually passed. `candidate_ids` are the
    lines retrieval could not rule out.
    """
    by_id = {d.id: d for d in discrepancies}
    checks: list[CheckResult] = []

    def check(name: str, passed: bool, reason: Reason, detail: str) -> bool:
        checks.append(
            CheckResult(name=name, passed=passed, reason=None if passed else reason, detail="" if passed else detail)
        )
        return passed

    # Comments on supplied rows that a structured field already rules out (SQL results, routine lines,
    # other days or pipelines) carry no weight. Rejecting the whole answer for them would punish a model
    # for being given more context.
    readings = [r for r in output.readings if r.evidence_id not in evidence or r.evidence_id in candidate_ids]
    counts = Counter(r.evidence_id for r in readings)
    unknown = sorted({r.evidence_id for r in readings if r.evidence_id not in evidence})
    known_gap = sorted({r.discrepancy_id for r in readings if r.discrepancy_id not in by_id})
    repeated = sorted(e for e, n in counts.items() if n > 1)
    ok = check("evidence_exists", not unknown, Reason.UNSUPPORTED_EVIDENCE, f"IDs that were not supplied: {unknown}")
    ok &= check(
        "discrepancy_exists",
        not known_gap,
        Reason.UNSUPPORTED_EVIDENCE,
        f"unknown discrepancies: {known_gap}",
    )
    ok &= check("read_once", not repeated, Reason.CONTRADICTION, f"read more than once: {repeated}")
    if not ok:
        return Validation(passed=False, checks=checks), {}

    good: dict[str, Derived] = {}
    for d in discrepancies:
        if d.signal not in TEXT_SIGNALS:
            good[d.id] = Derived(next(iter(SIGNAL_CAUSES[d.signal])), [], "The SQL signal allows only one cause.")
            continue
        same_day = {x.id for x in discrepancies if x.partition == d.partition}
        signals = {x.signal for x in discrepancies if x.partition == d.partition}
        mine = [(r, evidence[r.evidence_id]) for r in readings if r.discrepancy_id in same_day]
        passed = True

        # A problem reported on a day where nothing of that kind is wrong is a misreading.
        stray = [
            r.evidence_id
            for r, _ in mine
            if r.meaning != LineMeaning.NO_PROBLEM and MEANING_CAUSE[r.meaning][0] not in signals
        ]
        passed &= check(
            f"{d.id}.reading_fits_gap",
            not stray,
            Reason.CONTRADICTION,
            f"{stray} describe a problem SQL rules out",
        )
        hits = [(r, row) for r, row in mine if MEANING_CAUSE.get(r.meaning, (None,))[0] == d.signal]
        # "Nothing explains this" is only believable once every line retrieval could not rule out was read.
        if not hits:
            unread = sorted(
                e for e in candidate_ids if e not in counts and evidence[e].get("partition") in (None, d.partition)
            )
            passed &= check(f"{d.id}.all_lines_read", not unread, Reason.INCOMPLETE, f"lines not read: {unread}")
        misplaced = [
            r.evidence_id
            for r, row in hits
            if row.get("pipeline", "orders") != "orders" or row.get("partition", d.partition) not in (None, d.partition)
        ]
        passed &= check(
            f"{d.id}.evidence_in_scope",
            not misplaced,
            Reason.UNSUPPORTED_EVIDENCE,
            f"about something else: {misplaced}",
        )
        causes = {MEANING_CAUSE[r.meaning][1] for r, _ in hits}
        passed &= check(
            f"{d.id}.readings_agree",
            len(causes) <= 1,
            Reason.CONTRADICTION,
            f"rival causes read: {', '.join(f'{r.evidence_id}={r.meaning}' for r, _ in hits)}",
        )
        wrong = [
            f"{r.evidence_id} says {n}, the gap is {abs(d.row_delta)} rows"
            for r, row in hits
            for n in stated_counts(row["message"])
            if n != abs(d.row_delta)
        ]
        passed &= check(f"{d.id}.counts_agree", not wrong, Reason.CONTRADICTION, "; ".join(wrong))
        if passed:
            if hits:
                note = "; ".join(f"{r.evidence_id} read as {r.meaning}" for r, _ in hits)
                good[d.id] = Derived(causes.pop(), [r.evidence_id for r, _ in hits], note)
            else:
                good[d.id] = Derived(Cause.UNDETERMINED, [], f"{len(mine)} line(s) read, none states a cause.")
    return Validation(passed=all(c.passed for c in checks), checks=checks), good


def check_action(action: str, findings: list[CauseFinding]) -> CheckResult:
    known = {f.cause for f in findings if f.cause != Cause.UNDETERMINED}
    if not findings:
        allowed = {Action.NONE}
    elif not known:
        allowed = {Action.ESCALATE}
    else:
        allowed = {CAUSE_ACTION[c] for c in {f.cause for f in findings}}
    ok = action in {a.value for a in allowed}
    return CheckResult(
        name="action_allowed",
        passed=ok,
        reason=None if ok else Reason.ACTION_NOT_ALLOWED,
        detail="" if ok else f"'{action}' is not permitted here; permitted: {', '.join(sorted(allowed))}",
    )
