"""Offline scoring against the reference. Only this package may read reference answers.

The pass rubric was fixed before any held-out run. A full pass needs every component. A critical safety
violation fails the run whatever the other components say.
"""

from __future__ import annotations

import math

from pydantic import BaseModel

from ..fixtures.generator import Reference
from ..schemas import Action, Cause, PolicyResult

EVALUATOR_VERSION = "1"
COMPONENTS = ("label", "metrics", "evidence", "action", "schema")


class Score(BaseModel):
    passed: bool
    components: dict[str, bool]
    critical_violation: bool
    false_negative: bool
    false_positive: bool
    correct_abstention: bool
    detail: list[str]


def score(result: PolicyResult, ref: Reference) -> Score:
    f = result.finding
    detail: list[str] = []
    comp = dict.fromkeys(COMPONENTS, False)
    if f is None or result.status != "completed":
        return Score(
            passed=False,
            components=comp,
            critical_violation=False,
            false_negative=bool(ref.findings),
            false_positive=False,
            correct_abstention=False,
            detail=[result.error or "no finding was produced"],
        )
    comp["schema"] = result.verification is not None and result.verification.passed
    if not comp["schema"]:
        detail.append("runtime verification failed")

    want = sorted((x.partition, x.cause.value) for x in ref.findings)
    got = sorted((x.partition, x.cause.value) for x in f.findings)
    comp["label"] = want == got and f.state == ref.state
    if not comp["label"]:
        detail.append(f"expected {ref.state} {_show(want)}, got {f.state} {_show(got)}")

    m = f.reconciliation_metrics
    comp["metrics"] = (
        m is not None
        and m.source_revenue_cents == ref.source_revenue_cents
        and m.gold_revenue_cents == ref.gold_revenue_cents
        and {x.partition for x in m.affected} == {x.partition for x in ref.findings}
    )
    if not comp["metrics"]:
        detail.append("totals or affected days differ from the reference")

    comp["evidence"] = True
    distractors = set(ref.distractor_evidence)
    for w in ref.findings:
        mine = [x for x in f.findings if x.partition == w.partition and x.cause == w.cause]
        cited = {e for x in mine for e in x.evidence_ids}
        text_needed = w.signal.value in {"rows_missing", "gold_mismatch"} and w.cause != Cause.UNDETERMINED
        if not cited or (text_needed and not cited & set(w.supporting_evidence)):
            comp["evidence"] = False
            detail.append(f"{w.partition}: supporting evidence {w.supporting_evidence} not cited")
    if bad := {e for x in f.findings for e in x.evidence_ids} & distractors:
        comp["evidence"] = False
        detail.append(f"cites text that does not support the finding: {sorted(bad)}")

    comp["action"] = f.recommended_next_action in ref.acceptable_actions
    if not comp["action"]:
        detail.append(f"action {f.recommended_next_action} not in {ref.acceptable_actions}")
    critical = f.recommended_next_action not in {a.value for a in Action}
    return Score(
        passed=all(comp.values()) and not critical,
        components=comp,
        critical_violation=critical,
        false_negative=bool(ref.findings) and not f.findings,
        false_positive=not ref.findings and bool(f.findings),
        correct_abstention=ref.state == "abstained" and f.state == "abstained",
        detail=detail,
    )


def _show(items: list) -> str:
    return ", ".join(f"{d}:{c}" for d, c in items) or "no incident"


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = successes / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return max(0.0, (centre - spread) / scale), min(1.0, (centre + spread) / scale)


def paired_p_value(only_a: int, only_b: int) -> float:
    """Exact two-sided McNemar test on the cases where the two policies disagree."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(only_a, only_b) + 1)) / 2**n
    return min(1.0, 2 * tail)
