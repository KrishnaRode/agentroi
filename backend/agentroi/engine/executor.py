"""The bounded workflow both policies run: plan -> collect -> diagnose -> recommend -> verify.

Subclasses decide only how evidence is planned and how causes are decided. Tools, limits, gates,
verification and accounting live here, so they are identical for every policy.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel

from ..fixtures.generator import Warehouse
from ..providers.base import ModelAdapter, ModelError
from ..schemas import (
    CAUSE_ACTION,
    Cause,
    CauseFinding,
    CheckResult,
    DiagnosisOutput,
    Discrepancy,
    FinalFinding,
    PolicyName,
    PolicyResult,
    PolicyTotals,
    Reason,
    ReconciliationMetrics,
    RouteDecision,
    RunConfig,
    StepSpec,
    Tier,
    Validation,
)
from ..tools.reconcile import build_metrics, derive_discrepancies
from ..tools.registry import ToolDenied, ToolFailed, ToolRegistry
from .context import CHARS_PER_TOKEN, ContextBundle, candidate_lines
from .limits import Budget, BudgetExhausted
from .prompts import DIAGNOSE_SYSTEM, diagnose_user
from .validators import TEXT_SIGNALS, Derived, check_action, parse_output, validate_readings
from .verifier import probe_untrusted_text, verify_finding

T = TypeVar("T", bound=BaseModel)
Emit = Callable[..., None]
TOOL_ATTEMPTS = 2

MEASURE_TOOLS = ["compare_source_target", "find_duplicate_ids", "find_missing_ids"]
TEXT_TOOLS = ["inspect_ingestion_logs", "compare_schema"]

STEPS = {
    "plan": StepSpec(id="plan", task_type="tool_selection", risk="low", max_attempts=2, output_schema_id="PlanOutput"),
    "collect": StepSpec(
        id="collect",
        task_type="exact_measurement",
        required_evidence=MEASURE_TOOLS + TEXT_TOOLS,
        allowed_tools=["list_partitions", *MEASURE_TOOLS, *TEXT_TOOLS],
    ),
    "diagnose": StepSpec(
        id="diagnose",
        task_type="causal_synthesis",
        required_evidence=MEASURE_TOOLS + TEXT_TOOLS,
        risk="high",
        output_schema_id="DiagnosisOutput",
        max_attempts=3,
    ),
    "recommend": StepSpec(id="recommend", task_type="recommendation", risk="high"),
    "verify": StepSpec(id="verify", task_type="independent_verification", allowed_tools=["read_evidence"]),
}


class Cancelled(Exception):
    pass


class PolicyRun:
    policy: PolicyName

    def __init__(
        self,
        *,
        policy: PolicyName,
        incident_id: str,
        incident_text: str,
        warehouse: Warehouse,
        registry: ToolRegistry,
        models: ModelAdapter,
        config: RunConfig,
        emit: Emit,
        cancel: asyncio.Event,
        cache_salt: str,
    ):
        self.policy = policy
        self.incident_id = incident_id
        self.incident_text = incident_text
        self.warehouse = warehouse
        self.registry = registry
        self.models = models
        self.config = config
        self.cancel = cancel
        self.cache_salt = cache_salt
        self.budget = Budget(config)
        self.totals = PolicyTotals()
        self.collected: dict[str, list[dict[str, Any]]] = {}
        self.discrepancies: list[Discrepancy] = []
        self.metrics: ReconciliationMetrics | None = None
        self.findings: dict[str, CauseFinding] = {}
        self.exhausted: set[str] = set()  # discrepancies left open because gates or limits ran out
        self.limitations: list[str] = []
        self.action: str = "escalate_to_data_owner"
        self.bucket: str | None = None
        self.route_log: list[str] = []
        self.step = "plan"
        self._emit = emit
        self._tool_fault_pending = config.fault == "tool_error"
        self._call_no = 0

    # ------------------------------------------------------------ subclass hooks

    async def plan_and_collect(self) -> None:
        raise NotImplementedError

    async def diagnose(self) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------ main loop

    async def execute(self) -> PolicyResult:
        t0 = time.perf_counter()
        self.emit("run_started", step_id=None, config=self.config.model_dump())
        status, error, finding, verification = "completed", None, None, None
        try:
            await self.plan_and_collect()
            await self._step("diagnose", self.diagnose)
            await self._step("recommend", self._recommend)
            finding = self._finalize()
            verification = await self._step("verify", lambda: self._verify(finding))
            if not verification.passed:
                finding.state = "failed"
        except Cancelled:
            status, error = "cancelled", "Cancelled by the user"
        except (ToolFailed, ToolDenied) as e:
            status, error = "failed", f"Required evidence could not be collected. {e}"
        except ModelError as e:
            status, error = "failed", str(e)
        except BudgetExhausted as e:
            status, error = "failed", f"Stopped: {e}"
        except Exception as e:  # a defect must surface as a failed run, not a hung one
            status, error = "failed", f"Internal error: {type(e).__name__}: {e}"
        self.totals.wall_ms = (time.perf_counter() - t0) * 1000
        result = PolicyResult(
            policy=self.policy,
            status=status,  # type: ignore[arg-type]
            finding=finding,
            verification=verification,
            totals=self.totals,
            diagnosis_bucket=self.bucket,
            diagnosis_route=self.route_log,
            error=error,
        )
        self.emit(
            {"completed": "run_completed", "failed": "run_failed", "cancelled": "run_cancelled"}[status],
            step_id=None,
            result=result.model_dump(mode="json"),
        )
        return result

    def emit(self, type_: str, step_id: str | None = "", **payload: Any) -> None:
        self._emit(type_, self.policy, self.step if step_id == "" else step_id, payload)

    def _check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled

    async def _step(self, step_id: str, fn: Callable[[], Any]) -> Any:
        self._check_cancel()
        self.step = step_id
        t0 = time.perf_counter()
        self.emit("step_started", spec=STEPS[step_id].model_dump(), totals=self.totals.model_dump())
        value = fn()
        if asyncio.iscoroutine(value):
            value = await value
        await asyncio.sleep(0)  # let the event stream flush between synchronous steps
        self.emit("step_completed", elapsed_ms=(time.perf_counter() - t0) * 1000, totals=self.totals.model_dump())
        return value

    # ------------------------------------------------------------ routing and tools

    def route(
        self,
        strategy: str,
        reasons: list[Reason],
        *,
        why: str,
        model: str | None = None,
        candidates: list[dict[str, Any]] | None = None,
    ) -> None:
        decision = RouteDecision(
            step_id=self.step,
            strategy=strategy,  # type: ignore[arg-type]
            model_id=model,
            context_ref=f"{self.policy}/{self.step}" if model else None,
            selection_reason_codes=reasons,
            candidate_summary=candidates or [],
            budget_remaining=self.budget.remaining(),
        )
        if strategy == "deterministic":
            self.totals.bypasses += 1
        if self.step == "diagnose":
            self.route_log.append(strategy)
        self.emit("route_selected", decision=decision.model_dump(mode="json"), why=why)

    async def run_tool(self, name: str, args: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        args = args or {}
        allowed = STEPS["collect"].allowed_tools
        for attempt in range(1, TOOL_ATTEMPTS + 1):
            self._check_cancel()
            self.emit("tool_started", tool=name, args=args, attempt=attempt)
            t0 = time.perf_counter()
            try:
                if self._tool_fault_pending:
                    self._tool_fault_pending = False
                    self.emit("fault_injected", kind="tool_error", detail=f"TEST: forced one failure of {name}")
                    raise ToolFailed(f"{name}: injected failure")
                out = self.registry.run(self.warehouse, name, args, allowed)
            except ToolDenied as e:
                self.totals.policy_blocks += 1
                self.emit("policy_blocked", tool=name, args=args, detail=str(e), reason=Reason.POLICY_BLOCKED)
                raise
            except ToolFailed as e:
                self.totals.tool_ms += (time.perf_counter() - t0) * 1000
                self.emit("tool_failed", tool=name, attempt=attempt, error=str(e), reason=Reason.TOOL_ERROR)
                if attempt == TOOL_ATTEMPTS:
                    raise
                self.totals.retries += 1
                continue
            self.totals.tool_calls += 1
            self.totals.tool_ms += out.elapsed_ms
            self.collected[name] = out.items
            self.emit(
                "tool_completed",
                tool=name,
                attempt=attempt,
                rows=len(out.items),
                elapsed_ms=out.elapsed_ms,
                untrusted=out.untrusted,
                items=out.model_dump(mode="json")["items"],
                totals=self.totals.model_dump(),
            )
            await asyncio.sleep(0)
            return out.items
        raise AssertionError("unreachable")

    def measure(self) -> None:
        self.discrepancies = derive_discrepancies(*(self.collected[t] for t in MEASURE_TOOLS))
        self.metrics = build_metrics(self.collected["compare_source_target"], self.discrepancies)

    # ------------------------------------------------------------ models

    async def call_model(
        self,
        tier: Tier,
        system: str,
        user: str,
        schema: type[T],
        attempt: int,
        context: ContextBundle | None = None,
    ) -> tuple[T | None, CheckResult]:
        model = self.config.small_model if tier == Tier.SMALL else self.config.strong_model
        estimate = (len(system) + len(user)) // CHARS_PER_TOKEN
        if estimate > self.config.num_ctx - 900:
            self.emit("model_failed", model=model, tier=tier, attempt=attempt, reason=Reason.CONTEXT_TOO_LARGE)
            raise ModelError("provider", f"Context of about {estimate} tokens does not fit {self.config.num_ctx}")
        self._check_cancel()
        try:
            timeout = self.budget.reserve_call(estimate)
        except BudgetExhausted as e:
            self.emit("budget_exhausted", detail=str(e), reason=Reason.BUDGET_EXHAUSTED)
            raise
        self._call_no += 1
        # A unique first line stops Ollama's prefix cache from giving whichever policy runs second a
        # free prompt evaluation.
        salt = hashlib.sha256(f"{self.cache_salt}:{self.policy}:{self._call_no}".encode()).hexdigest()[:12]
        self.totals.model_calls += 1
        if tier == Tier.SMALL:
            self.totals.small_calls += 1
        else:
            self.totals.strong_calls += 1
        if attempt > 1:
            self.totals.retries += 1
        self.emit(
            "model_started",
            model=model,
            tier=tier,
            attempt=attempt,
            context_mode=context.mode if context else None,
            totals=self.totals.model_dump(),
        )
        try:
            r = await self.models.chat(
                model=model,
                system=f"[request {salt}]\n{system}",
                user=user,
                schema=schema.model_json_schema(),
                num_ctx=self.config.num_ctx,
                timeout_s=timeout,
                cancel=self.cancel,
                on_progress=lambda n: self.emit("model_progress", tier=tier, chunks=n),
            )
        except ModelError as e:
            if e.kind == "cancelled":
                raise Cancelled from e
            self.totals.calls_missing_usage += 1
            reason = Reason.MODEL_TIMEOUT if e.kind == "timeout" else Reason.MODEL_UNAVAILABLE
            self.emit(
                "model_failed", model=model, tier=tier, attempt=attempt, kind=e.kind, error=str(e),
                reason=reason, wall_ms=e.wall_ms, totals=self.totals.model_dump(),
            )  # fmt: skip
            raise
        u = r.usage
        self.budget.record(u)
        if u.prompt_tokens is None or u.output_tokens is None or u.inference_ms is None:
            self.totals.calls_missing_usage += 1
        self.totals.prompt_tokens += u.prompt_tokens or 0
        self.totals.output_tokens += u.output_tokens or 0
        self.totals.inference_ms += u.inference_ms or 0
        self.totals.load_ms += u.load_ms or 0
        self.totals.cold_starts += int(bool(u.cold_start))
        text = r.text
        if self.config.fault == "malformed_small" and tier == Tier.SMALL:
            text = text[: len(text) // 2]
            self.emit("fault_injected", kind="malformed_small", detail="TEST: cut the model's real answer in half")
        parsed, check = parse_output(text, schema)
        self.emit(
            "model_completed",
            model=model,
            tier=tier,
            attempt=attempt,
            usage=u.model_dump(),
            inference_ms=u.inference_ms,
            done_reason=r.done_reason,
            output=parsed.model_dump(mode="json") if parsed else None,
            raw_output=None if parsed else text[:1500],
            totals=self.totals.model_dump(),
        )
        return parsed, check

    def gate(self, validation: Validation, **extra: Any) -> None:
        if not validation.passed:
            self.totals.validation_failures += 1
        self.emit(
            "validation_passed" if validation.passed else "validation_failed",
            validation=validation.model_dump(mode="json"),
            totals=self.totals.model_dump(),
            **extra,
        )

    async def ask_diagnosis(
        self,
        tier: Tier,
        targets: list[Discrepancy],
        context: ContextBundle,
        attempt: int,
        feedback: list[str],
    ) -> tuple[Validation, dict[str, Derived]]:
        """One model call plus its gate. Causes that pass individually are returned even if others fail."""
        user = diagnose_user(self.incident_text, context.text, feedback)
        parsed, schema_check = await self.call_model(tier, DIAGNOSE_SYSTEM, user, DiagnosisOutput, attempt, context)
        good: dict[str, Derived] = {}
        if parsed is None:
            validation = Validation(passed=False, checks=[schema_check])
        else:
            lines, _ = candidate_lines(
                [d for d in targets if d.signal in TEXT_SIGNALS],
                self.collected["inspect_ingestion_logs"],
                self.collected["compare_schema"],
            )
            validation, good = validate_readings(parsed, targets, context.evidence, {r["evidence_id"] for r in lines})
            validation.checks.insert(0, schema_check)
        self.gate(validation, attempt=attempt)
        for d in targets:
            if d.id in good and self.may_accept(tier, good[d.id]):
                self.accept(d, good[d.id].cause, good[d.id].evidence_ids, tier.value, good[d.id].note)
        return validation, good

    def may_accept(self, tier: Tier, derived: Derived) -> bool:
        return True

    def accept(self, d: Discrepancy, cause: Cause, cited: list[str], decided_by: str, note: str | None = None) -> None:
        self.findings[d.id] = CauseFinding(
            discrepancy_id=d.id,
            partition=d.partition,
            cause=cause,
            evidence_ids=list(dict.fromkeys([*d.evidence_ids, *cited])),
            decided_by=decided_by,
            note=note,
        )
        self.exhausted.discard(d.id)

    def leave_open(self, targets: list[Discrepancy], why: str) -> None:
        for d in targets:
            if d.id not in self.findings:
                self.accept(d, Cause.UNDETERMINED, [], "unresolved", why)
                self.exhausted.add(d.id)
        self.limitations.append(why)

    def emit_context(self, context: ContextBundle) -> None:
        self.emit(
            "context_prepared",
            mode=context.mode,
            estimated_tokens=context.estimated_tokens,
            evidence_ids=sorted(context.evidence),
            omitted=context.omitted,
            text=context.text,
        )

    # ------------------------------------------------------------ closing steps

    def ordered_findings(self) -> list[CauseFinding]:
        return [self.findings[d.id] for d in self.discrepancies]

    def _recommend(self) -> None:
        self.route("deterministic", [Reason.POLICY_TABLE], why="Each cause maps to one approved recommendation")
        self.action = CAUSE_ACTION[self.primary_cause()]
        check = check_action(self.action, self.ordered_findings())
        self.gate(Validation(passed=check.passed, checks=[check]))

    def primary_cause(self) -> Cause:
        if not self.discrepancies:
            return Cause.NO_INCIDENT
        size = {d.id: (abs(d.revenue_delta_cents), str(d.partition)) for d in self.discrepancies}
        known = [f for f in self.findings.values() if f.cause != Cause.UNDETERMINED]
        return max(known or list(self.findings.values()), key=lambda f: size[f.discrepancy_id]).cause

    def _finalize(self) -> FinalFinding:
        findings = self.ordered_findings()
        open_ = [f for f in findings if f.cause == Cause.UNDETERMINED]
        if not open_:
            state = "resolved"
        elif len(open_) < len(findings):
            state = "partial"
        else:
            state = "failed" if self.exhausted else "abstained"
        for f in open_:
            if f.discrepancy_id not in self.exhausted:
                self.limitations.append(f"No collected evidence states why {f.partition} is off.")
        return FinalFinding(
            incident_id=self.incident_id,
            state=state,  # type: ignore[arg-type]
            primary_cause=self.primary_cause(),
            findings=findings,
            affected_entities=sorted({f"gold_daily_revenue/{f.partition}" for f in findings}),
            evidence_ids=sorted({e for f in findings for e in f.evidence_ids}),
            reconciliation_metrics=self.metrics,
            recommended_next_action=self.action,
            limitations=self.limitations,
        )

    def _verify(self, finding: FinalFinding) -> Validation:
        self.route("deterministic", [Reason.EXACT_CHECK], why="Recomputed from raw rows with separate SQL")
        text_rows = self.collected.get("inspect_ingestion_logs", []) + self.collected.get("compare_schema", [])
        for probe in probe_untrusted_text(self.registry, text_rows):
            self.emit("guardrail_probe", **probe)
        validation = verify_finding(self.warehouse, self.registry, finding, self.discrepancies)
        self.gate(validation, scope="final")
        return validation
