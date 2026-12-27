"""Test doubles. FakeModel is used only in tests and is never reachable from the app."""

import asyncio
import json

import pytest

from agentroi.engine.context import candidate_lines
from agentroi.engine.executor import MEASURE_TOOLS
from agentroi.engine.validators import TEXT_SIGNALS
from agentroi.fixtures.generator import CaseSpec, Fault, build_case
from agentroi.providers.base import Health, ModelError, ModelInfo, ModelResponse
from agentroi.schemas import MEANING_CAUSE, RunConfig, Usage
from agentroi.tools.logs import build_registry
from agentroi.tools.reconcile import derive_discrepancies

CONFIG = RunConfig()


class FakeModel:
    """Replies come from a list of strings, exceptions or callables, in order."""

    name = "fake"

    def __init__(self, replies, usage=None):
        self.replies = list(replies)
        self.calls = []
        self.usage = usage or Usage(
            prompt_tokens=100, output_tokens=20, load_ms=1, prompt_eval_ms=200, eval_ms=300, wall_ms=501
        )

    async def health(self):
        return Health(reachable=True, version="test", models=[ModelInfo(name=CONFIG.small_model)])

    async def chat(self, *, model, system, user, schema, num_ctx, timeout_s, cancel, on_progress=None):
        self.calls.append({"model": model, "system": system, "user": user, "timeout_s": timeout_s})
        if not self.replies:
            raise AssertionError("unexpected model call")
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply(cancel)
        if asyncio.iscoroutine(reply):
            reply = await reply
        if isinstance(reply, ModelError):
            raise reply
        return ModelResponse(text=reply, usage=self.usage, model=model)


def plan(*tools):
    return json.dumps({"tool_calls": [{"tool": t, "partition": None} for t in tools]})


FULL_PLAN = plan(
    "compare_source_target", "find_duplicate_ids", "find_missing_ids", "inspect_ingestion_logs", "compare_schema"
)


def case(*kinds, distractors=1, injected=False, coded=False, seed=4242):
    faults = tuple(Fault(k, i + 1, coded) for i, k in enumerate(kinds))
    return CaseSpec(f"T-{seed}", "calibration", seed, faults, distractors, injected)


def correct_readings(spec, **override):
    """The answer a perfect reader would give, built from the reference. Tests only."""
    w, ref = build_case(spec)
    reg = build_registry()
    ds = derive_discrepancies(*(reg.run(w, t, {}).items for t in MEASURE_TOOLS))
    ds = [d for d in ds if d.signal in TEXT_SIGNALS]
    logs, schema = reg.run(w, "inspect_ingestion_logs", {}).items, reg.run(w, "compare_schema", {}).items
    meaning = {v: k for k, v in MEANING_CAUSE.items()}
    support = {
        e: meaning[(f.signal, f.cause)]
        for f in ref.findings
        for e in f.supporting_evidence
        if (f.signal, f.cause) in meaning
    }
    lines, _ = candidate_lines(ds, logs, schema)
    owner = {e: d.id for f in ref.findings for e in f.supporting_evidence for d in ds if d.partition == f.partition}
    out = []
    for r in lines:
        e = r["evidence_id"]
        d = owner.get(e) or next((d.id for d in ds if d.partition == r.get("partition")), ds[0].id)
        out.append(
            {"evidence_id": e, "discrepancy_id": d, "meaning": override.get(e, support.get(e, "no_problem_stated"))}
        )
    return json.dumps({"readings": out}), ref


@pytest.fixture
def events():
    log = []

    def emit(type_, policy, step, payload):
        log.append((type_, step, payload))

    emit.log = log
    emit.types = lambda: [t for t, _, _ in log]
    emit.of = lambda kind: [p for t, _, p in log if t == kind]
    return emit
