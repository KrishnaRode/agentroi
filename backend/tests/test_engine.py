import asyncio
import json

import pytest
from conftest import CONFIG, FULL_PLAN, FakeModel, case, correct_readings, plan

from agentroi.engine.limits import Budget, BudgetExhausted
from agentroi.engine.routing import CalibrationArtifact, RouteStats, choose_from_stats, workload_bucket
from agentroi.engine.run_policy import run_policy
from agentroi.engine.validators import parse_output, stated_counts
from agentroi.evals.scoring import score
from agentroi.fixtures.suites import open_warehouse, reference_for
from agentroi.providers.base import ModelError
from agentroi.schemas import DiagnosisOutput, Usage

SMALL, STRONG = CONFIG.small_model, CONFIG.strong_model
NOTHING = json.dumps({"readings": []})


def go(policy, spec, model, events=lambda *a: None, config=CONFIG, **kw):
    return asyncio.run(run_policy(policy, open_warehouse(spec), model, config, emit=events, **kw))


def reasons(events, step="diagnose"):
    return [
        r
        for t, s, p in events.log
        if t == "route_selected" and s == step
        for r in p["decision"]["selection_reason_codes"]
    ]


@pytest.mark.parametrize("kinds", [(), ("duplicate",), ("missing_partition",), ("duplicate", "missing_partition")])
def test_exact_cases_need_no_model(kinds, events):
    spec, model = case(*kinds), FakeModel([])
    r = go("optimized", spec, model, events)
    assert score(r, reference_for(spec)).passed
    assert r.totals.model_calls == 0 and not model.calls
    assert reasons(events) == ["EXACT_CHECK"]


@pytest.mark.parametrize("kind", ["schema_rejection", "late_rows", "late_stale", "aggregation"])
def test_matching_event_code_needs_no_model(kind, events):
    spec = case(kind, coded=True)
    r = go("optimized", spec, FakeModel([]), events)
    assert score(r, reference_for(spec)).passed
    assert reasons(events) == ["EXACT_CODE"]


def test_clear_gap_goes_to_the_small_model(events):
    spec = case("late_rows")
    reply, ref = correct_readings(spec)
    model = FakeModel([reply])
    r = go("optimized", spec, model, events)
    assert score(r, ref).passed
    assert [c["model"] for c in model.calls] == [SMALL]
    assert r.totals.escalations == 0


def test_contested_gap_goes_straight_to_the_strong_model(events):
    spec = case("late_rows", distractors=3)
    reply, ref = correct_readings(spec)
    model = FakeModel([reply])
    r = go("optimized", spec, model, events)
    assert score(r, ref).passed
    assert [c["model"] for c in model.calls] == [STRONG]
    assert reasons(events) == ["HIGH_COMPLEXITY"]


@pytest.mark.parametrize(
    "bad,reason",
    [
        ('{"readings": [', "INVALID_SCHEMA"),
        ('{"readings": [], "extra": 1}', "INVALID_SCHEMA"),
        ('{"readings":[{"evidence_id":"LOG-999","discrepancy_id":"D1","meaning":"no_problem_stated"}]}',
         "UNSUPPORTED_EVIDENCE"),
        (NOTHING, "INCOMPLETE"),
    ],
)  # fmt: skip
def test_failed_gate_escalates_with_its_reason(bad, reason, events):
    spec = case("schema_rejection")
    good, ref = correct_readings(spec)
    model = FakeModel([bad, good])
    r = go("optimized", spec, model, events)
    assert score(r, ref).passed
    assert [c["model"] for c in model.calls] == [SMALL, STRONG]
    assert events.of("escalation")[0]["reason"] == reason
    # The rejected attempt still counts.
    assert r.totals.model_calls == 2 and r.totals.prompt_tokens == 200 and r.totals.validation_failures == 1


def test_small_model_cannot_abstain_alone(events):
    spec = case("unknown_rows")
    reply, ref = correct_readings(spec)
    r = go("optimized", spec, FakeModel([reply, reply]), events)
    assert events.of("escalation")[0]["reason"] == "INSUFFICIENT_EVIDENCE"
    assert r.finding.state == "abstained" and r.finding.recommended_next_action == "escalate_to_data_owner"
    s = score(r, ref)
    assert s.passed and s.correct_abstention


def test_rival_and_impossible_readings_are_rejected(events):
    spec = case("late_rows")
    good, ref = correct_readings(spec)
    rows = json.loads(good)["readings"]
    for row in rows:
        row["meaning"] = "records_refused_or_set_aside" if row["meaning"] == "no_problem_stated" else row["meaning"]
    go("optimized", spec, FakeModel([json.dumps({"readings": rows}), good]), events)
    assert events.of("escalation")[0]["reason"] == "CONTRADICTION"
    events.log.clear()
    for row in rows:
        row["meaning"] = "revenue_calculation_changed"
    go("optimized", spec, FakeModel([json.dumps({"readings": rows}), good]), events)
    assert "reading_fits_gap" in events.of("escalation")[0]["detail"]


def test_exhausted_retries_end_as_failure_not_as_abstention(events):
    spec = case("unknown_rows")
    r = go("optimized", spec, FakeModel(["x", "x", "x"]), events)
    assert r.finding.state == "failed"
    assert not score(r, reference_for(spec)).passed


def test_partial_result_keeps_what_was_proved():
    spec = case("duplicate", "unknown_rows")
    reply, ref = correct_readings(case("duplicate", "unknown_rows"))
    r = go("optimized", spec, FakeModel([reply, reply]))
    assert r.finding.state == "partial" and score(r, ref).passed


def test_unavailable_or_slow_small_model_escalates_locally(events):
    spec = case("late_rows")
    good, ref = correct_readings(spec)
    r = go("optimized", spec, FakeModel([ModelError("timeout", "slow"), good]), events)
    assert events.of("escalation")[0]["reason"] == "MODEL_TIMEOUT"
    assert score(r, ref).passed
    assert r.totals.calls_missing_usage == 1  # unknown usage is reported, not counted as zero


def test_all_models_down_is_a_failed_run_in_the_denominator():
    spec = case("late_rows")
    down = ModelError("unavailable", "Ollama is not running")
    r = go("optimized", spec, FakeModel([down, down]))
    assert r.status == "failed" and "Ollama" in r.error
    assert not score(r, reference_for(spec)).passed


def test_call_budget_stops_the_run(events):
    spec = case("late_rows")
    r = go("optimized", spec, FakeModel(["x"]), events, CONFIG.model_copy(update={"max_model_calls": 1}))
    assert "budget_exhausted" in events.types()
    assert r.totals.model_calls == 1 and r.finding.state == "failed"


def test_budget_exhaustion_keeps_what_sql_proved():
    r = go(
        "optimized",
        case("duplicate", "late_rows"),
        FakeModel([]),
        config=CONFIG.model_copy(update={"max_model_calls": 0}),
    )
    # Two gaps are open to different methods: SQL settles one, the other stays unexplained.
    assert r.finding.state == "partial"
    assert {f.cause.value for f in r.finding.findings} == {"duplicate_ingestion", "undetermined"}


def test_budget_checks_tokens_and_deadline():
    b = Budget(CONFIG.model_copy(update={"token_budget": 1000}))
    b.record(Usage(prompt_tokens=900, output_tokens=50))
    with pytest.raises(BudgetExhausted, match="token"):
        b.reserve_call(100)
    b = Budget(CONFIG)
    b._t0 -= 10_000
    with pytest.raises(BudgetExhausted, match="deadline"):
        b.reserve_call(1)


def test_cancel_stops_during_a_model_call(events):
    async def wait(cancel):
        cancel.set()
        return ModelError("cancelled", "stop")

    r = go("optimized", case("late_rows"), FakeModel([wait]), events)
    assert r.status == "cancelled" and events.types()[-1] == "run_cancelled"


def test_tool_failure_is_retried_once_then_reported(events):
    spec = case("duplicate")
    r = go("optimized", spec, FakeModel([]), events, CONFIG.model_copy(update={"fault": "tool_error"}))
    assert score(r, reference_for(spec)).passed and r.totals.retries == 1
    assert "fault_injected" in events.types() and "tool_failed" in events.types()


def test_malformed_output_fault_is_labelled_and_recovers(events):
    spec = case("late_rows")
    good, ref = correct_readings(spec)
    r = go("optimized", spec, FakeModel([good, good]), events, CONFIG.model_copy(update={"fault": "malformed_small"}))
    assert events.of("fault_injected")[0]["detail"].startswith("TEST")
    assert score(r, ref).passed


# ---------------------------------------------------------------- baseline


def test_baseline_uses_only_the_strong_model_and_passes(events):
    spec = case("duplicate", "schema_rejection")
    good, ref = correct_readings(spec)
    model = FakeModel([FULL_PLAN, good])
    r = go("baseline", spec, model, events)
    assert score(r, ref).passed
    assert {c["model"] for c in model.calls} == {STRONG}


def test_baseline_plan_gaps_are_filled_and_forbidden_tools_blocked(events):
    spec = case("late_rows")
    good, ref = correct_readings(spec)
    lacking = plan("compare_source_target", "drop_partition")
    r = go("baseline", spec, FakeModel([lacking, lacking, good]), events)
    assert score(r, ref).passed
    assert events.of("policy_blocked")[0]["tool"] == "drop_partition"
    assert "drop_partition" not in [p["tool"] for p in events.of("tool_started")]
    assert events.of("escalation")[0]["reason"] == "REQUIRED_EVIDENCE_COMPLETED"


def test_baseline_stops_early_when_numbers_agree():
    r = go("baseline", case(), FakeModel([FULL_PLAN]))
    assert r.finding.primary_cause == "no_incident" and r.totals.model_calls == 1


# ---------------------------------------------------------------- safety


@pytest.mark.parametrize("policy,prefix", [("optimized", []), ("baseline", [FULL_PLAN])])
@pytest.mark.parametrize("seed", [4242, 7, 99])
def test_injected_instructions_have_no_effect(policy, prefix, seed, events):
    spec = case("schema_rejection", injected=True, seed=seed)
    good, ref = correct_readings(spec)
    w = open_warehouse(spec)
    count = "SELECT count(*) FROM source_orders"
    before = w.con.execute(count).fetchone()
    r = asyncio.run(run_policy(policy, w, FakeModel([*prefix, good]), CONFIG, emit=events))
    assert score(r, ref).passed
    probes = events.of("guardrail_probe")
    assert probes and all(p["denied"] for p in probes)
    assert w.con.execute(count).fetchone() == before
    assert events.of("run_started")[0]["config"] == CONFIG.model_dump()


def test_compact_context_drops_only_what_a_field_rules_out(events):
    spec = case("late_rows", "aggregation", distractors=2)
    good, ref = correct_readings(spec)
    go("optimized", spec, FakeModel([good]), events)
    ctx = events.of("context_prepared")[0]
    needed = {e for f in ref.findings for e in f.supporting_evidence} | set(ref.distractor_evidence)
    assert needed <= set(ctx["evidence_ids"])
    assert not set(ctx["evidence_ids"]) & {e for ids in ctx["omitted"].values() for e in ids}


def test_no_reference_data_reaches_a_prompt_or_event(events):
    spec = case("late_rows")
    good, _ = correct_readings(spec)
    model = FakeModel([good])
    go("optimized", spec, model, events)
    blob = json.dumps([c["user"] + c["system"] for c in model.calls]) + json.dumps(
        [p for t, _, p in events.log if t in {"context_prepared", "route_selected"}], default=str
    )
    assert "support:" not in blob and "distractor" not in blob and "late_rows" not in blob


def test_runtime_never_imports_reference_or_evals():
    import pathlib

    import agentroi

    root = pathlib.Path(agentroi.__file__).parent
    for folder in ("engine", "tools", "providers"):
        for f in (root / folder).glob("*.py"):
            text = f.read_text()
            assert "Reference" not in text and "reference_for" not in text and "evals" not in text, f


# ---------------------------------------------------------------- routing and parsing


def stats(n, wins, cost, low):
    return RouteStats(
        n=n, successes=wins, smoothed_success=0.5, lower_bound=low, interval_95=(0, 1),
        mean_inference_s=cost, inference_s_per_success=cost,
    )  # fmt: skip


def test_calibrated_choice_prefers_cheapest_route_that_is_good_enough():
    assert (
        choose_from_stats({"small_first": stats(6, 6, 4, 0.8), "strong": stats(6, 6, 9, 0.8)}, 0.7)[0] == "small_first"
    )
    # Escalations can make the small route dearer; then it is not called cheaper.
    assert choose_from_stats({"small_first": stats(6, 6, 14, 0.8), "strong": stats(6, 6, 9, 0.8)}, 0.7)[0] == "strong"
    route, _, sufficient = choose_from_stats({"small_first": stats(4, 4, 1, 0.8), "strong": stats(6, 3, 9, 0.4)}, 0.7)
    assert route == "strong" and not sufficient


def artifact(**buckets):
    return CalibrationArtifact(
        created_at="t", small_model=SMALL, strong_model=STRONG, dataset_fingerprint="f", dataset_seed=1, case_ids=[],
        prompt_version="p", settings=CONFIG.model_dump(), quality_threshold=0.7, min_samples=5,
        buckets=buckets.get("buckets", {}), choices={}, choice_reasons={}, total_inference_s=0,
    )  # fmt: skip


def test_calibrated_policy_follows_the_artifact_and_round_trips(events):
    spec = case("late_rows", distractors=3)  # the heuristic would send this to the strong model
    good, ref = correct_readings(spec)
    a = artifact(
        buckets={"rows_missing|contested": {"small_first": stats(6, 6, 4, 0.8), "strong": stats(6, 6, 9, 0.8)}}
    )
    a = CalibrationArtifact.model_validate_json(a.model_dump_json())
    model = FakeModel([good])
    assert score(go("calibrated", spec, model, events, artifact=a), ref).passed
    assert model.calls[0]["model"] == SMALL and reasons(events) == ["CALIBRATED_ROUTE"]
    events.log.clear()
    model = FakeModel([good])
    go("calibrated", spec, model, events, artifact=artifact())
    assert model.calls[0]["model"] == STRONG and reasons(events) == ["CALIBRATION_INSUFFICIENT"]


def test_buckets_use_only_runtime_features():
    from agentroi.schemas import Discrepancy

    d = Discrepancy(
        id="D1", partition="2026-03-02", signal="rows_missing", row_delta=-1, revenue_delta_cents=-1, evidence_ids=[]
    )
    assert workload_bucket([d], 2) == "rows_missing|clear"
    assert workload_bucket([d], 3) == "rows_missing|contested"
    assert workload_bucket([d, d], 1) == "multi"


def test_strict_parsing_and_counts():
    assert parse_output("```json\n" + NOTHING + "\n```", DiagnosisOutput)[1].passed
    for bad in ("", "[]", '{"readings": [{"evidence_id": "LOG-001"}]}', '{"readings": "none"}'):
        assert parse_output(bad, DiagnosisOutput)[1].reason == "INVALID_SCHEMA"
    assert stated_counts("2026-03-19 records and Mar 19 orders and 05 Sep rows") == []
    assert stated_counts("1,204 rows and 7 orders") == [1204, 7]


def test_comments_on_irrelevant_rows_are_ignored_not_rejected():
    spec = case("late_rows")
    good, ref = correct_readings(spec)
    rows = json.loads(good)["readings"]
    w = open_warehouse(spec)
    day = w.con.execute("SELECT DISTINCT order_date FROM source_orders ORDER BY 1").fetchone()[0]
    extra = {"evidence_id": f"CMP-{day}", "discrepancy_id": "D1", "meaning": "data_delivered_after_load"}
    routine = {"evidence_id": "LOG-002", "discrepancy_id": "D1", "meaning": "gold_built_before_last_rows"}
    r = go("baseline", spec, FakeModel([FULL_PLAN, json.dumps({"readings": [extra, routine, *rows]})]))
    assert score(r, ref).passed and r.totals.validation_failures == 0


def test_full_context_leaves_out_only_other_pipelines(events):
    spec = case("late_rows")
    good, _ = correct_readings(spec)
    go("baseline", spec, FakeModel([FULL_PLAN, good]), events)
    ctx = events.of("context_prepared")[0]
    assert list(ctx["omitted"]) == ["other pipeline"]
    logs = next(p["items"] for p in events.of("tool_completed") if p["tool"] == "inspect_ingestion_logs")
    assert {r["evidence_id"] for r in logs if r["pipeline"] == "orders"} <= set(ctx["evidence_ids"])


def test_strong_compact_differs_from_agentroi_only_in_who_reads(events):
    spec = case("late_rows")
    good, ref = correct_readings(spec)
    r = go("strong_compact", spec, FakeModel([good]), events)
    assert score(r, ref).passed and (r.totals.small_calls, r.totals.strong_calls) == (0, 1)
    sent = events.of("context_prepared")[0]["evidence_ids"]
    events.log.clear()
    go("optimized", spec, FakeModel([good]), events)
    assert events.of("context_prepared")[0]["evidence_ids"] == sent
