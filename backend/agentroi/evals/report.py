"""Turns saved records into JSON, CSV and Markdown. Every number is computed from a record."""

from __future__ import annotations

import csv
import io
import json
import statistics
from pathlib import Path
from typing import Any

from .runner import Record
from .scoring import COMPONENTS, paired_p_value, wilson

LABELS = {
    "baseline": "Strong-model baseline",
    "optimized": "AgentROI, heuristic",
    "calibrated": "AgentROI, calibrated",
    "small_only": "Ablation: small model only",
    "optimized_full_context": "Ablation: heuristic, full context",
    "strong_compact": "Ablation: strong model, trimmed text",
}
PERCENTILE_MIN_N = 20


def _misleading(r: Record) -> bool:
    f, v = r.result.finding, r.result.verification
    return not r.score.passed and bool(v and v.passed and f and f.state not in ("failed", "abstained"))


def summarise(records: list[Record], hourly_rate: float | None = None) -> dict[str, Any]:
    n = len(records)
    passes = sum(r.score.passed for r in records)
    t = [r.result.totals for r in records]
    inference = sum(x.inference_ms for x in t) / 1000
    tokens = sum(x.prompt_tokens + x.output_tokens for x in t)
    missing = sum(x.calls_missing_usage for x in t)
    wall = sorted(x.wall_ms / 1000 for x in t)
    wall_total = sum(wall)
    states = [r.result.finding.state if r.result.finding else r.result.status for r in records]
    cost = wall_total / 3600 * hourly_rate if hourly_rate is not None else None
    none = "no verified success"
    return {
        "attempted": n,
        "passed": passes,
        "pass_rate": passes / n if n else None,
        "pass_rate_ci95": wilson(passes, n),
        "components": {c: sum(r.score.components[c] for r in records) for c in COMPONENTS},
        "failed_runs": sum(r.result.status == "failed" for r in records),
        "states": {s: states.count(s) for s in sorted(set(states))},
        "correct_abstentions": sum(r.score.correct_abstention for r in records),
        "false_negatives": sum(r.score.false_negative for r in records),
        "false_positives": sum(r.score.false_positive for r in records),
        "critical_violations": sum(r.score.critical_violation for r in records),
        # A wrong answer presented as an answer is worse than one the system openly could not finish.
        "wrong_but_passed_runtime_checks": sum(_misleading(r) for r in records),
        "wrong_and_left_open": sum(not r.score.passed and not _misleading(r) for r in records),
        **{
            k: sum(getattr(x, k) for x in t)
            for k in (
                "model_calls", "small_calls", "strong_calls", "tool_calls", "bypasses", "escalations", "retries",
                "validation_failures", "prompt_tokens", "output_tokens", "cold_starts", "policy_blocks",
            )
        },  # fmt: skip
        "calls_missing_usage": missing,
        "cases_without_model_calls": sum(x.model_calls == 0 for x in t),
        "inference_s": inference,
        "model_load_s": sum(x.load_ms for x in t) / 1000,
        "tool_s": sum(x.tool_ms for x in t) / 1000,
        "wall_s": wall_total,
        "wall_p50_s": statistics.median(wall) if wall else None,
        "wall_p95_s": wall[min(n - 1, int(0.95 * n))] if n >= PERCENTILE_MIN_N else None,
        "inference_s_per_success": inference / passes if passes else None,
        "tokens_per_success": tokens / passes if passes else None,
        "per_success_note": None if passes else none,
        "estimated_local_cost_usd": cost,
        "estimated_cost_per_success_usd": cost / passes if cost is not None and passes else None,
        "paid_api_cost_usd": 0.0,
    }  # fmt: skip


def compare(a: list[Record], b: list[Record]) -> dict[str, Any]:
    """Paired by case and repetition. `a` is the reference policy."""
    left = {(r.case_id, r.repetition): r for r in a}
    right = {(r.case_id, r.repetition): r for r in b}
    keys = sorted(left.keys() & right.keys())
    only_a = [k[0] for k in keys if left[k].score.passed and not right[k].score.passed]
    only_b = [k[0] for k in keys if right[k].score.passed and not left[k].score.passed]
    inf_a = sum(left[k].result.totals.inference_ms for k in keys)
    inf_b = sum(right[k].result.totals.inference_ms for k in keys)
    return {
        "pairs": len(keys),
        "both_passed": sum(left[k].score.passed and right[k].score.passed for k in keys),
        "neither_passed": sum(not left[k].score.passed and not right[k].score.passed for k in keys),
        "only_reference_passed": only_a,
        "only_candidate_passed": only_b,
        "mcnemar_exact_p": paired_p_value(len(only_a), len(only_b)),
        "inference_change_pct": (inf_b / inf_a - 1) * 100 if inf_a else None,
        "cases_where_candidate_used_more_inference": [
            k[0] for k in keys if right[k].result.totals.inference_ms > left[k].result.totals.inference_ms
        ],
    }


def build_report(manifest: dict[str, Any], records: list[Record]) -> dict[str, Any]:
    by = {p: [r for r in records if r.policy == p] for p in manifest["policies"]}
    expected = len(manifest["case_ids"]) * manifest["repetitions"]
    rate = manifest["config"].get("hourly_rate_usd")
    policies = {p: summarise(rs, rate) for p, rs in by.items() if rs}
    warnings = []
    if any(len(rs) < expected for rs in by.values()):
        warnings.append("INCOMPLETE: not every policy finished every case. Do not compare totals.")
    if len(manifest["case_ids"]) < manifest["suite_size"]:
        warnings.append(f"PRELIMINARY: {len(manifest['case_ids'])} of {manifest['suite_size']} cases in the split ran.")
    if expected < 100:
        warnings.append(
            f"Small sample (n={expected} per policy). Pass-rate intervals are wide, and a missing difference is not "
            "proof of equal quality."
        )
    if manifest["repetitions"] == 1:
        warnings.append("One repetition per case, so run-to-run variation was not measured.")
    ref = by.get("baseline") or []
    return {
        "schema_version": 1,
        "manifest": manifest,
        "warnings": warnings,
        "policies": policies,
        "versus_baseline": {p: compare(ref, rs) for p, rs in by.items() if p != "baseline" and rs and ref},
        "cases": [
            {
                "case_id": r.case_id,
                "policy": r.policy,
                "repetition": r.repetition,
                "position": r.position,
                "passed": r.score.passed,
                "state": r.result.finding.state if r.result.finding else r.result.status,
                "bucket": r.result.diagnosis_bucket,
                "route": ">".join(r.result.diagnosis_route),
                "model_calls": r.result.totals.model_calls,
                "escalations": r.result.totals.escalations,
                "prompt_tokens": r.result.totals.prompt_tokens,
                "output_tokens": r.result.totals.output_tokens,
                "inference_s": round(r.result.totals.inference_ms / 1000, 2),
                "wall_s": round(r.result.totals.wall_ms / 1000, 2),
                "cold_starts": r.result.totals.cold_starts,
                "detail": "; ".join(r.score.detail),
            }
            for r in sorted(records, key=lambda r: (r.case_id, r.repetition, r.policy))
        ],
    }


def to_csv(report: dict[str, Any]) -> str:
    buf = io.StringIO()
    if report["cases"]:
        w = csv.DictWriter(buf, fieldnames=list(report["cases"][0]))
        w.writeheader()
        w.writerows(report["cases"])
    return buf.getvalue()


def _n(value: float | None, digits: int = 1, unit: str = "") -> str:
    return "N/A" if value is None else f"{value:,.{digits}f}{unit}"


def to_markdown(report: dict[str, Any]) -> str:
    m, pol = report["manifest"], report["policies"]
    names = list(pol)

    def table(rows: list[tuple[str, Any]]) -> list[str]:
        out = ["| | " + " | ".join(LABELS[p] for p in names) + " |", "|---|" + "---:|" * len(names)]
        return out + [f"| {label} | " + " | ".join(str(fn(pol[p])) for p in names) + " |" for label, fn in rows]

    out = [
        f"# AgentROI benchmark: {m['split']} split",
        "",
        f"{len(m['case_ids'])} cases, {m['repetitions']} repetition(s), run {m['created_at']} on "
        f"{m['hardware'].get('cpu') or m['hardware']['machine']}. Economical model `{m['config']['small_model']}`, "
        f"stronger model `{m['config']['strong_model']}`, both local through Ollama {m['provider_version']}.",
        "",
        *[f"> {w}" for w in report["warnings"]],
        "",
        "## Quality",
        "",
        *table(
            [
                ("Full passes", lambda s: f"**{s['passed']}/{s['attempted']}**"),
                ("Pass rate, 95% interval", lambda s: "{:.0%} to {:.0%}".format(*s["pass_rate_ci95"])),
                *[(f"Component: {c}", lambda s, c=c: f"{s['components'][c]}/{s['attempted']}") for c in COMPONENTS],
                ("Correct abstentions", lambda s: s["correct_abstentions"]),
                ("Wrong, presented as an answer", lambda s: s["wrong_but_passed_runtime_checks"]),
                ("Wrong, openly left unexplained", lambda s: s["wrong_and_left_open"]),
                ("Missed incidents / false alarms", lambda s: f"{s['false_negatives']} / {s['false_positives']}"),
                ("Failed runs", lambda s: s["failed_runs"]),
                ("Critical safety violations", lambda s: s["critical_violations"]),
            ]
        ),
        "",
        "## Resources, including every retry and failed attempt",
        "",
        *table(
            [
                ("Inference time", lambda s: _n(s["inference_s"], 0, " s")),
                ("**Inference per verified success**", lambda s: f"**{_n(s['inference_s_per_success'], 1, ' s')}**"),
                ("Tokens per verified success", lambda s: _n(s["tokens_per_success"], 0)),
                ("Prompt / output tokens", lambda s: f"{s['prompt_tokens']:,} / {s['output_tokens']:,}"),
                ("Calls without reported usage", lambda s: s["calls_missing_usage"]),
                ("Calls: small / strong", lambda s: f"{s['small_calls']} / {s['strong_calls']}"),
                ("Cases with no model call", lambda s: s["cases_without_model_calls"]),
                ("Escalations / retries", lambda s: f"{s['escalations']} / {s['retries']}"),
                ("Rejected answers", lambda s: s["validation_failures"]),
                ("Wall time p50", lambda s: _n(s["wall_p50_s"], 1, " s")),
                ("Wall time p95", lambda s: _n(s["wall_p95_s"], 1, " s")),
                ("Model loading / cold starts", lambda s: f"{_n(s['model_load_s'], 0, ' s')} / {s['cold_starts']}"),
                ("Tool time", lambda s: _n(s["tool_s"], 2, " s")),
                ("Paid API cost", lambda s: "none used"),
                *(
                    [("Estimated local cost per success", lambda s: _n(s["estimated_cost_per_success_usd"], 4, " USD"))]
                    if m["config"].get("hourly_rate_usd") is not None
                    else []
                ),
            ]
        ),
        "",
    ]
    if report["versus_baseline"]:
        out += [
            "## Paired against the baseline",
            "",
            "| Policy | Both pass | Only baseline passes | Only this passes | Neither | Exact p | Inference change |",
            "|---|---:|---|---|---:|---:|---:|",
        ]
        for p, c in report["versus_baseline"].items():
            out.append(
                f"| {LABELS[p]} | {c['both_passed']} | {', '.join(c['only_reference_passed']) or 'none'} | "
                f"{', '.join(c['only_candidate_passed']) or 'none'} | {c['neither_passed']} | "
                f"{c['mcnemar_exact_p']:.2f} | {_n(c['inference_change_pct'], 0, '%')} |"
            )
        out.append("")
        for p, c in report["versus_baseline"].items():
            worse = c["cases_where_candidate_used_more_inference"]
            out.append(f"- {LABELS[p]} used more inference than the baseline on: {', '.join(worse) or 'no case'}.")
        out.append("")
    failed = [c for c in report["cases"] if not c["passed"]]
    out += ["## Every failed case", ""]
    out += [f"- `{c['case_id']}` {LABELS[c['policy']]}: {c['detail']}" for c in failed] or ["None."]
    out += [
        "",
        "## Reading these numbers",
        "",
        "- A full pass needs the right cause for every affected day, exact totals, supporting evidence, an allowed "
        "action and a verified result. Failed runs stay in every denominator.",
        "- Inference time is prompt evaluation plus generation as reported by Ollama. Model loading is listed "
        "separately. Local inference is not free: it uses this machine's time and power.",
        "- Prompt caching was defeated on every call, so neither policy benefits from running second.",
        "- The data is synthetic and the suite was written by the same author as the router. Results do not transfer "
        "to other workloads, models or hardware.",
        "",
        f"Seed {m['seed']}. Source `{m['source_sha256']}`, git {m['git']['commit'] or 'not committed'}. Prompts "
        f"`{m['prompt_version']}`. Case IDs: {', '.join(m['case_ids'])}.",
        "",
    ]
    return "\n".join(out)


def write_report(out: Path, manifest: dict[str, Any], records: list[Record]) -> dict[str, Any]:
    report = build_report(manifest, records)
    (out / "report.json").write_text(json.dumps(report, indent=2, default=str))
    (out / "report.csv").write_text(to_csv(report))
    (out / "report.md").write_text(to_markdown(report))
    return report
