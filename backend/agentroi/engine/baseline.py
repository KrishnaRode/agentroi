"""Strong-model baseline: the larger model picks the tools and reads the full evidence for every incident.

It is meant to be a credible production agent. Arithmetic is done by the same SQL tools, it stops early
when the numbers already agree, planning is one call for all tools, and the same code derives causes and
actions from its readings. It simply never asks whether the larger model was needed.
"""

from __future__ import annotations

from ..schemas import PlanOutput, Reason, Tier, Validation
from ..tools.registry import ToolDenied
from .context import build_context
from .executor import MEASURE_TOOLS, STEPS, TEXT_TOOLS, PolicyRun
from .limits import BudgetExhausted
from .prompts import plan_system, plan_user

DIAGNOSE_ATTEMPTS = 2


class BaselineRun(PolicyRun):
    async def plan_and_collect(self) -> None:
        self._planned: list[str] = []
        await self._step("plan", self._plan)
        await self._step("collect", self._collect)

    async def _plan(self) -> None:
        allowed = STEPS["collect"].allowed_tools
        required = MEASURE_TOOLS + TEXT_TOOLS
        missing: list[str] = []
        self.route(
            "strong",
            [Reason.BASELINE_STRONG],
            model=self.config.strong_model,
            why="The model picks the tools",
        )
        for attempt in range(1, STEPS["plan"].max_attempts + 1):
            plan, check = await self.call_model(
                Tier.STRONG,
                plan_system(self.registry, allowed),
                plan_user(self.incident_text, missing),
                PlanOutput,
                attempt,
            )
            for request in plan.tool_calls if plan else []:
                args = {"partition": request.partition} if request.partition else {}
                try:
                    self.registry.authorize(request.tool, args, allowed)
                except ToolDenied as e:
                    self.totals.policy_blocks += 1
                    self.emit(
                        "policy_blocked",
                        tool=request.tool,
                        args=args,
                        detail=str(e),
                        reason=Reason.POLICY_BLOCKED,
                    )
                    continue
                # Collected for all days: a per-day answer would hide other affected days.
                if request.tool not in self._planned:
                    self._planned.append(request.tool)
            missing = [t for t in required if t not in self._planned]
            if not missing:
                self.gate(Validation(passed=True, checks=[check]))
                return
            check = check.model_copy(
                update={
                    "passed": False,
                    "reason": check.reason or Reason.INCOMPLETE,
                    "detail": f"plan lacks {missing}",
                }
            )
            self.gate(Validation(passed=False, checks=[check]))
        self.emit("escalation", reason=Reason.REQUIRED_EVIDENCE_COMPLETED, detail=f"Runtime added {missing}")
        self._planned += missing

    async def _collect(self) -> None:
        self.route("deterministic", [Reason.EXACT_CHECK], why="Same SQL tools as the other policy")
        for name in self._planned:
            await self.run_tool(name)
        self.measure()

    async def diagnose(self) -> None:
        if not self.discrepancies:
            self.route("deterministic", [Reason.EXACT_CHECK], why="Ledger and gold agree on every day")
            return
        self.route(
            "strong",
            [Reason.BASELINE_STRONG],
            model=self.config.strong_model,
            why="The stronger model reads all evidence",
        )
        context = build_context("full", self.discrepancies, self.collected)
        self.emit_context(context)
        feedback: list[str] = []
        try:
            for attempt in range(1, DIAGNOSE_ATTEMPTS + 1):
                validation, _ = await self.ask_diagnosis(Tier.STRONG, self.discrepancies, context, attempt, feedback)
                if validation.passed:
                    return
                feedback = [c.detail for c in validation.failures]
        except BudgetExhausted as e:
            self.leave_open(self.discrepancies, f"Stopped early: {e}.")
            return
        self.leave_open(self.discrepancies, "No model answer passed the checks within the retry limit.")
