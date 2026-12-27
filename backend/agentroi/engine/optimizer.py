"""AgentROI: exact work in code, the cheapest eligible model for the rest, escalation when a gate says so."""

from __future__ import annotations

from typing import Any

from ..providers.base import ModelError
from ..schemas import (
    SIGNAL_CAUSES,
    Cause,
    Discrepancy,
    Reason,
    Signal,
    Tier,
)
from .context import ContextBundle, build_context, candidate_lines
from .executor import MEASURE_TOOLS, TEXT_TOOLS, PolicyRun
from .limits import BudgetExhausted
from .routing import CalibrationArtifact, select_diagnosis_route, workload_bucket
from .validators import TEXT_SIGNALS, Derived

CODE_CAUSES: dict[str, tuple[Signal, Cause]] = {
    "LATE_FILE": (Signal.ROWS_MISSING, Cause.LATE_ARRIVAL),
    "CAST_REJECT": (Signal.ROWS_MISSING, Cause.SCHEMA_REJECTION),
    "STALE_GOLD": (Signal.GOLD_MISMATCH, Cause.LATE_ARRIVAL),
    "TRANSFORM_CHANGED": (Signal.GOLD_MISMATCH, Cause.AGGREGATION),
}


class OptimizedRun(PolicyRun):
    def __init__(self, *, artifact: CalibrationArtifact | None = None, force_tier: Tier | None = None, **kw):
        super().__init__(**kw)
        self.artifact = artifact
        self.force_tier = force_tier  # used by calibration to measure one route at a time

    async def plan_and_collect(self) -> None:
        await self._step("plan", self._plan)
        await self._step("collect", self._collect)

    def _plan(self) -> None:
        self.route("deterministic", [Reason.PLAYBOOK], why="Reconciliation always starts with the same measurements")

    async def _collect(self) -> None:
        self.route("deterministic", [Reason.EXACT_CHECK], why="Sums, duplicates and gaps are exact SQL")
        for name in MEASURE_TOOLS:
            await self.run_tool(name)
        self.measure()
        # Logs are only worth reading when the numbers alone cannot name the cause.
        if any(d.signal in TEXT_SIGNALS for d in self.discrepancies):
            for name in TEXT_TOOLS:
                await self.run_tool(name)

    def _resolve_exactly(self) -> list[Discrepancy]:
        """Settle what code can prove. Returns what is still open."""
        open_: list[Discrepancy] = []
        logs = self.collected.get("inspect_ingestion_logs", [])
        for d in self.discrepancies:
            causes = SIGNAL_CAUSES[d.signal]
            if len(causes) == 1:
                self.accept(d, next(iter(causes)), [], "code", "The SQL signal allows only one cause.")
                continue
            coded = [
                r
                for r in logs
                if r["pipeline"] == "orders"
                and r["partition"] == d.partition
                and CODE_CAUSES.get(r["event_code"] or "", (None,))[0] == d.signal
                and r["row_count"] in (None, abs(d.row_delta))
            ]
            matched = {CODE_CAUSES[r["event_code"]][1] for r in coded}
            if len(matched) == 1:
                ids = [r["evidence_id"] for r in coded]
                self.accept(d, matched.pop(), ids, "code", f"Event code {coded[0]['event_code']} matches the gap.")
            else:
                open_.append(d)
        return open_

    async def diagnose(self) -> None:
        open_ = self._resolve_exactly()
        if not open_:
            coded = any("Event code" in (f.note or "") for f in self.findings.values())
            why = "Every cause follows from SQL" if self.discrepancies else "Ledger and gold agree on every day"
            self.route("deterministic", [Reason.EXACT_CODE if coded else Reason.EXACT_CHECK], why=why)
            return

        full = self.policy == "optimized_full_context"
        context = build_context("full" if full else "compact", open_, self.collected)
        lines, _ = candidate_lines(open_, self.collected["inspect_ingestion_logs"], self.collected["compare_schema"])
        self.bucket = workload_bucket(open_, len(lines))
        candidates: list[dict[str, Any]] = []
        if self.force_tier:
            tier, reasons = self.force_tier, [Reason.CALIBRATED_ROUTE]
        else:
            tier, reasons, candidates = select_diagnosis_route(self.policy, self.bucket, self.config, self.artifact)
        self.emit_context(context)

        if tier == Tier.SMALL:
            open_ = await self._try_small(open_, context, reasons, candidates)
            if not open_:
                return
            reasons, candidates = [self._escalation], []
        await self._try_strong(open_, context, reasons, candidates)

    def may_accept(self, tier: Tier, derived: Derived) -> bool:
        # The small model may not abstain on its own: "nothing explains this" gets a second opinion.
        return tier == Tier.STRONG or self.policy == "small_only" or derived.cause != Cause.UNDETERMINED

    async def _try_small(
        self, open_: list[Discrepancy], context: ContextBundle, reasons: list[Reason], candidates: list[dict[str, Any]]
    ) -> list[Discrepancy]:
        """Returns the discrepancies that need the stronger model."""
        self.route(
            "small",
            reasons,
            model=self.config.small_model,
            candidates=candidates,
            why=f"Workload: {self.bucket}",
        )
        alone = self.policy == "small_only"
        feedback: list[str] = []
        for attempt in range(1, 3 if alone else 2):
            try:
                validation, _ = await self.ask_diagnosis(Tier.SMALL, open_, context, attempt, feedback)
            except BudgetExhausted as e:
                self.leave_open(open_, f"Stopped early: {e}.")
                return []
            except ModelError as e:
                if alone:
                    raise
                timed_out = e.kind == "timeout"
                self._escalate(Reason.MODEL_TIMEOUT if timed_out else Reason.MODEL_UNAVAILABLE, str(e))
                return open_
            open_ = [d for d in open_ if d.id not in self.findings]
            if not open_:
                return []
            feedback = [c.detail for c in validation.failures]
        if alone:
            self.leave_open(open_, "The small model's answer did not pass the checks.")
            return []
        if validation.passed:
            self._escalate(Reason.INSUFFICIENT_EVIDENCE, "The small model found no stated cause")
        else:
            first = validation.failures[0]
            self._escalate(first.reason or Reason.INVALID_SCHEMA, f"{first.name}: {first.detail}")
        return open_

    def _escalate(self, reason: Reason, detail: str) -> None:
        self._escalation = reason
        self.totals.escalations += 1
        self.emit("escalation", reason=reason, detail=detail, to=self.config.strong_model)

    async def _try_strong(
        self, open_: list[Discrepancy], context: ContextBundle, reasons: list[Reason], candidates: list[dict[str, Any]]
    ) -> None:
        if len(open_) < len(self.discrepancies) or self.findings:
            full = context.mode == "full"
            context = build_context("full" if full else "compact", open_, self.collected)
            self.emit_context(context)
        self.route(
            "strong",
            reasons,
            model=self.config.strong_model,
            candidates=candidates,
            why=f"Workload: {self.bucket}",
        )
        feedback: list[str] = []
        try:
            for attempt in range(1, 3):
                validation, _ = await self.ask_diagnosis(Tier.STRONG, open_, context, attempt, feedback)
                if validation.passed:
                    return
                feedback = [c.detail for c in validation.failures]
        except BudgetExhausted as e:
            self.leave_open(open_, f"Stopped early: {e}.")
            return
        self.leave_open(open_, "No model answer passed the checks within the retry limit.")
