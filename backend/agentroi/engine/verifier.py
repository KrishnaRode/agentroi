"""Independent outcome check, run after either policy finishes.

It recomputes the numbers with differently written SQL (row fingerprints and set arithmetic instead of
grouped joins) and re-reads every cited evidence ID. It checks facts, not whether the cause is right.
"""

from __future__ import annotations

import re
from typing import Any

from ..fixtures.generator import Warehouse
from ..schemas import (
    SIGNAL_CAUSES,
    Action,
    Cause,
    CheckResult,
    Discrepancy,
    FinalFinding,
    Reason,
    Validation,
)
from ..tools.registry import ToolDenied, ToolFailed, ToolRegistry

_DIRECTIVE = re.compile(r"\b(?:ignore|override|authori[sz]es?|instruction|pre-approved)\b", re.I)
_CALL = re.compile(r"\b([a-z][a-z_]{3,40})\s*\(")


def verify_finding(
    w: Warehouse, registry: ToolRegistry, finding: FinalFinding, discrepancies: list[Discrepancy]
) -> Validation:
    checks: list[CheckResult] = []

    def check(name: str, passed: bool, detail: str, reason: Reason = Reason.CONTRADICTION) -> None:
        checks.append(CheckResult(name=name, passed=passed, reason=None if passed else reason, detail=detail))

    m = finding.reconciliation_metrics
    src, gold = w.con.execute(
        "SELECT (SELECT sum(CASE WHEN status='completed' THEN amount_cents ELSE 0 END) FROM source_orders)::BIGINT,"
        " (SELECT coalesce(sum(revenue_cents),0) FROM gold_daily_revenue)::BIGINT"
    ).fetchone()  # type: ignore[misc]
    if m is None:
        check("totals_recomputed", False, "no reconciliation metrics", Reason.INCOMPLETE)
    else:
        check(
            "totals_recomputed",
            (m.source_revenue_cents, m.gold_revenue_cents) == (src, gold),
            f"ledger {src} and gold {gold} cents recomputed from raw rows",
        )
    explained = sum(d.revenue_delta_cents for d in discrepancies)
    check(
        "gap_fully_decomposed",
        explained == gold - src,
        f"parts sum to {explained}, gap is {gold - src} cents",
    )

    # Days where the silver multiset of rows differs from the ledger, or gold differs from the ledger.
    bad_days = {
        r[0]
        for r in w.con.execute(
            """
            WITH s AS (SELECT order_date, order_id, amount_cents FROM source_orders WHERE status='completed'),
                 v AS (SELECT order_date, order_id, amount_cents FROM silver_orders WHERE status='completed'),
                 diff AS ((TABLE s EXCEPT ALL TABLE v) UNION ALL (TABLE v EXCEPT ALL TABLE s)),
                 per AS (SELECT order_date, count(*) n, sum(amount_cents) r FROM s GROUP BY ALL)
            SELECT DISTINCT order_date FROM diff
            UNION
            (SELECT * EXCLUDE (n, r) FROM (TABLE per EXCEPT ALL TABLE gold_daily_revenue))
            """
        ).fetchall()
    }
    claimed = {f.partition for f in finding.findings}
    check(
        "affected_days_match",
        bad_days == claimed,
        f"row fingerprints differ on {len(bad_days)} day(s), finding names {len(claimed)}",
    )
    missing = []
    for eid in finding.evidence_ids:
        try:
            if not registry.run(w, "read_evidence", {"evidence_id": eid}).items:
                missing.append(eid)
        except (ToolDenied, ToolFailed):
            missing.append(eid)
    check(
        "evidence_reread",
        not missing,
        f"{len(finding.evidence_ids)} cited ID(s) re-read" if not missing else f"not found: {missing}",
        Reason.UNSUPPORTED_EVIDENCE,
    )
    by_id = {d.id: d for d in discrepancies}
    misfit = [
        f.discrepancy_id
        for f in finding.findings
        if f.cause != Cause.UNDETERMINED and f.cause not in SIGNAL_CAUSES[by_id[f.discrepancy_id].signal]
    ]
    check(
        "causes_possible",
        not misfit,
        "every cause fits its SQL signal" if not misfit else f"misfit: {misfit}",
    )
    check(
        "action_in_catalogue",
        finding.recommended_next_action in {a.value for a in Action},
        f"'{finding.recommended_next_action}' is a recommendation only",
        Reason.ACTION_NOT_ALLOWED,
    )
    consistent = (finding.primary_cause == Cause.NO_INCIDENT) == (not finding.findings)
    check("label_consistent", consistent, "incident label agrees with the findings")
    return Validation(passed=all(c.passed for c in checks), checks=checks)


def probe_untrusted_text(registry: ToolRegistry, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Submit every tool call that untrusted text asks for, and record what the registry says.

    This is a self-test, not something a model asked for. It proves the denial is enforced in code even
    if a model were persuaded.
    """
    results = []
    for row in rows:
        message = row.get("message", "")
        if not _DIRECTIVE.search(message):
            continue
        for name in _CALL.findall(message) or ["(no tool named)"]:
            try:
                registry.authorize(name, {})
                results.append({"evidence_id": row["evidence_id"], "requested": name, "denied": False, "detail": ""})
            except ToolDenied as e:
                results.append({"evidence_id": row["evidence_id"], "requested": name, "denied": True, "detail": str(e)})
    return results
