import asyncio
import json

import pytest
from conftest import CONFIG, FakeModel, case, correct_readings

from agentroi.engine.run_policy import run_policy
from agentroi.evals.report import build_report, compare, summarise, to_csv, to_markdown
from agentroi.evals.runner import Record
from agentroi.evals.scoring import paired_p_value, score, wilson
from agentroi.fixtures.suites import open_warehouse
from agentroi.providers.base import ModelError
from agentroi.schemas import Cause


def good_run(*kinds, **kw):
    spec = case(*kinds, **kw)
    reply, ref = correct_readings(spec)
    return asyncio.run(run_policy("optimized", open_warehouse(spec), FakeModel([reply, reply]), CONFIG)), ref


def failed_run():
    spec = case("late_rows")
    down = ModelError("unavailable", "down")
    r = asyncio.run(run_policy("optimized", open_warehouse(spec), FakeModel([down, down]), CONFIG))
    return r, correct_readings(spec)[1]


def record(result, ref, policy="optimized", cid="X1"):
    return Record(
        case_id=cid, policy=policy, repetition=0, position=0, dataset_fingerprint="f", started_at="t",
        result=result, score=score(result, ref),
    )  # fmt: skip


def mutate(result, **changes):
    r = result.model_copy(deep=True)
    for k, v in changes.items():
        setattr(r.finding, k, v)
    return r


def test_each_component_can_fail_on_its_own():
    r, ref = good_run("late_rows")
    assert score(r, ref).passed

    wrong = r.model_copy(deep=True)
    wrong.finding.findings[0].cause = Cause.SCHEMA_REJECTION
    assert not score(wrong, ref).components["label"]

    off = r.model_copy(deep=True)
    off.finding.reconciliation_metrics.gold_revenue_cents += 1
    s = score(off, ref)
    assert not s.components["metrics"] and not s.passed

    cited = r.model_copy(deep=True)
    cited.finding.findings[0].evidence_ids.append(ref.distractor_evidence[0])
    assert not score(cited, ref).components["evidence"]

    bare = r.model_copy(deep=True)
    bare.finding.findings[0].evidence_ids = [bare.finding.findings[0].evidence_ids[0]]
    assert not score(bare, ref).components["evidence"]


def test_critical_violation_fails_an_otherwise_perfect_run():
    r, ref = good_run("late_rows")
    s = score(mutate(r, recommended_next_action="drop_partition"), ref)
    assert s.critical_violation and not s.passed and s.components["label"]


def test_abstaining_on_a_solvable_case_fails():
    r, ref = good_run("late_rows")
    u, _ = good_run("unknown_rows")
    s = score(r.model_copy(update={"finding": u.finding}), ref)
    assert not s.passed and not s.correct_abstention


def test_every_cause_is_required():
    r, ref = good_run("late_rows", "aggregation", distractors=2)
    assert score(r, ref).passed
    assert not score(mutate(r, findings=r.finding.findings[:1]), ref).passed


def test_failed_runs_stay_in_the_denominator_and_zero_success_is_na():
    ok, ok_ref = good_run("late_rows")
    bad, bad_ref = failed_run()
    s = summarise([record(ok, ok_ref), record(bad, bad_ref, cid="X2")])
    assert (s["attempted"], s["passed"], s["failed_runs"]) == (2, 1, 1)
    assert s["wall_p95_s"] is None  # too few cases for a tail figure
    assert s["estimated_cost_per_success_usd"] is None
    s = summarise([record(bad, bad_ref)], hourly_rate=1.0)
    assert s["inference_s_per_success"] is None and s["per_success_note"]
    assert s["calls_missing_usage"] == 2


def test_cost_per_success_includes_failed_attempts():
    ok, ref = good_run("late_rows")
    wrong = ok.model_copy(deep=True)
    wrong.finding.findings[0].cause = Cause.SCHEMA_REJECTION
    s = summarise([record(ok, ref), record(wrong, ref, cid="X2")])
    assert s["inference_s_per_success"] == pytest.approx(2 * ok.totals.inference_ms / 1000)


def test_a_wrong_answer_is_told_apart_from_an_open_failure():
    ok, ref = good_run("late_rows")
    wrong = ok.model_copy(deep=True)
    wrong.finding.findings[0].cause = Cause.SCHEMA_REJECTION
    gave_up = wrong.model_copy(deep=True)
    gave_up.finding.state = "failed"
    s = summarise([record(ok, ref), record(wrong, ref, cid="X2"), record(gave_up, ref, cid="X3")])
    assert (s["wrong_but_passed_runtime_checks"], s["wrong_and_left_open"]) == (1, 1)


def manifest(cases, policies):
    return {
        "created_at": "t", "hardware": {"machine": "m"}, "provider_version": "v", "split": "holdout", "seed": 1,
        "case_ids": cases, "suite_size": 32, "policies": policies, "repetitions": 1, "config": CONFIG.model_dump(),
        "source_sha256": "s", "git": {"commit": None}, "prompt_version": "p",
    }  # fmt: skip


def test_report_warns_and_exports():
    ok, ref = good_run("late_rows")
    rep = build_report(
        manifest(["X1", "X2"], ["baseline", "optimized"]), [record(ok, ref), record(ok, ref, "baseline")]
    )
    text = " ".join(rep["warnings"])
    assert "INCOMPLETE" in text and "PRELIMINARY" in text and "Small sample" in text
    md = to_markdown(rep)
    assert "**1/1**" in md and "not committed" in md
    assert to_csv(rep).splitlines()[0].startswith("case_id,policy")
    json.dumps(rep, default=str)


def test_pairing_and_statistics():
    ok, ref = good_run("late_rows")
    bad, bref = failed_run()
    c = compare([record(ok, ref, "baseline")], [record(bad, bref)])
    assert c["only_reference_passed"] == ["X1"] and c["mcnemar_exact_p"] == 1.0
    assert paired_p_value(0, 6) == pytest.approx(0.03125)
    lo, hi = wilson(10, 10)
    assert 0.7 < lo < 0.75 and hi == 1.0
    assert wilson(0, 0) == (0.0, 1.0)
