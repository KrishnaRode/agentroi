"""Typed contracts shared by the runtime, tools, evaluator and API."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- domain


class Cause(StrEnum):
    NO_INCIDENT = "no_incident"
    DUPLICATE = "duplicate_ingestion"
    MISSING_PARTITION = "missing_partition"
    SCHEMA_REJECTION = "schema_rejection"
    AGGREGATION = "aggregation_error"
    LATE_ARRIVAL = "late_arrival"
    UNDETERMINED = "undetermined"


class Signal(StrEnum):
    """What SQL alone can prove about a discrepancy."""

    DUPLICATE_ROWS = "duplicate_rows"
    PARTITION_ABSENT = "partition_absent"
    ROWS_MISSING = "rows_missing"
    GOLD_MISMATCH = "gold_mismatch"


# The structural signal limits which causes are even possible.
SIGNAL_CAUSES: dict[Signal, frozenset[Cause]] = {
    Signal.DUPLICATE_ROWS: frozenset({Cause.DUPLICATE}),
    Signal.PARTITION_ABSENT: frozenset({Cause.MISSING_PARTITION}),
    Signal.ROWS_MISSING: frozenset({Cause.LATE_ARRIVAL, Cause.SCHEMA_REJECTION, Cause.UNDETERMINED}),
    Signal.GOLD_MISMATCH: frozenset({Cause.AGGREGATION, Cause.LATE_ARRIVAL, Cause.UNDETERMINED}),
}


class Action(StrEnum):
    """Recommendations only. AgentROI has no tool that can carry any of them out."""

    NONE = "no_action"
    DEDUPE = "propose_dedupe_and_rebuild"
    BACKFILL = "propose_backfill_partition"
    REPROCESS_REJECTS = "propose_fix_cast_and_reprocess_rejects"
    FIX_TRANSFORM = "propose_fix_transform_and_rebuild"
    REBUILD_LATE = "propose_rebuild_with_late_data"
    ESCALATE = "escalate_to_data_owner"


CAUSE_ACTION: dict[Cause, Action] = {
    Cause.NO_INCIDENT: Action.NONE,
    Cause.DUPLICATE: Action.DEDUPE,
    Cause.MISSING_PARTITION: Action.BACKFILL,
    Cause.SCHEMA_REJECTION: Action.REPROCESS_REJECTS,
    Cause.AGGREGATION: Action.FIX_TRANSFORM,
    Cause.LATE_ARRIVAL: Action.REBUILD_LATE,
    Cause.UNDETERMINED: Action.ESCALATE,
}


class Discrepancy(Strict):
    """One provable difference between ledger and gold, derived in code."""

    id: str
    partition: date
    signal: Signal
    row_delta: int
    revenue_delta_cents: int
    evidence_ids: list[str]


class PartitionMetrics(Strict):
    partition: date
    source_rows: int
    gold_rows: int
    source_revenue_cents: int
    gold_revenue_cents: int


class ReconciliationMetrics(Strict):
    source_revenue_cents: int
    gold_revenue_cents: int
    delta_cents: int
    source_rows: int
    gold_rows: int
    affected: list[PartitionMetrics]


class CauseFinding(Strict):
    discrepancy_id: str
    partition: date
    cause: Cause
    evidence_ids: list[str]
    decided_by: str
    note: str | None = None


RunState = Literal["resolved", "partial", "abstained", "failed"]


class FinalFinding(Strict):
    incident_id: str
    state: RunState
    primary_cause: Cause
    findings: list[CauseFinding]
    affected_entities: list[str]
    evidence_ids: list[str]
    reconciliation_metrics: ReconciliationMetrics | None
    recommended_next_action: str
    limitations: list[str]


# ---------------------------------------------------------------- model output


class LineMeaning(StrEnum):
    """What one log or change line states. Asked for before any cause is named."""

    REFUSED = "records_refused_or_set_aside"
    LATE_DELIVERY = "data_delivered_after_load"
    GOLD_STALE = "gold_built_before_last_rows"
    FORMULA = "revenue_calculation_changed"
    NO_PROBLEM = "no_problem_stated"


MEANING_CAUSE: dict[LineMeaning, tuple[Signal, Cause]] = {
    LineMeaning.REFUSED: (Signal.ROWS_MISSING, Cause.SCHEMA_REJECTION),
    LineMeaning.LATE_DELIVERY: (Signal.ROWS_MISSING, Cause.LATE_ARRIVAL),
    LineMeaning.GOLD_STALE: (Signal.GOLD_MISMATCH, Cause.LATE_ARRIVAL),
    LineMeaning.FORMULA: (Signal.GOLD_MISMATCH, Cause.AGGREGATION),
}


class LineReading(Strict):
    evidence_id: str = Field(max_length=20)
    discrepancy_id: str = Field(max_length=12)
    meaning: LineMeaning


class DiagnosisOutput(Strict):
    """Models only read text. Causes and actions are derived from these readings in code, because the
    mapping is a fixed table and both models were seen to get it wrong when asked."""

    readings: list[LineReading] = Field(max_length=16)


class ToolRequest(Strict):
    tool: str = Field(max_length=60)
    partition: str | None = Field(default=None, max_length=20)


class PlanOutput(Strict):
    tool_calls: list[ToolRequest] = Field(min_length=1, max_length=8)


# ---------------------------------------------------------------- execution


class Tier(StrEnum):
    SMALL = "small"
    STRONG = "strong"


class Reason(StrEnum):
    EXACT_CHECK = "EXACT_CHECK"
    EXACT_CODE = "EXACT_CODE"
    PLAYBOOK = "PLAYBOOK"
    POLICY_TABLE = "POLICY_TABLE"
    BASELINE_STRONG = "BASELINE_STRONG"
    SMALL_MODEL_ELIGIBLE = "SMALL_MODEL_ELIGIBLE"
    SMALL_ONLY_ABLATION = "SMALL_ONLY_ABLATION"
    STRONG_ONLY_ABLATION = "STRONG_ONLY_ABLATION"
    HIGH_COMPLEXITY = "HIGH_COMPLEXITY"
    CALIBRATED_ROUTE = "CALIBRATED_ROUTE"
    CALIBRATION_INSUFFICIENT = "CALIBRATION_INSUFFICIENT"
    INVALID_SCHEMA = "INVALID_SCHEMA"
    UNSUPPORTED_EVIDENCE = "UNSUPPORTED_EVIDENCE"
    CONTRADICTION = "CONTRADICTION"
    INCOMPLETE = "INCOMPLETE"
    ACTION_NOT_ALLOWED = "ACTION_NOT_ALLOWED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    REQUIRED_EVIDENCE_COMPLETED = "REQUIRED_EVIDENCE_COMPLETED"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    MODEL_TIMEOUT = "MODEL_TIMEOUT"
    CONTEXT_TOO_LARGE = "CONTEXT_TOO_LARGE"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    TOOL_ERROR = "TOOL_ERROR"


class StepSpec(Strict):
    id: str
    task_type: str
    required_evidence: list[str] = []
    risk: Literal["low", "medium", "high"] = "low"
    allowed_tools: list[str] = []
    output_schema_id: str | None = None
    max_attempts: int = 1
    timeout_ms: int = 90_000


class RouteDecision(Strict):
    step_id: str
    strategy: Literal["deterministic", "small", "strong", "abstain"]
    model_id: str | None = None
    context_ref: str | None = None
    selection_reason_codes: list[Reason]
    candidate_summary: list[dict[str, Any]] = []
    budget_remaining: dict[str, float] = {}


class Usage(Strict):
    """Provider-reported numbers. None means "not reported", never zero."""

    prompt_tokens: int | None = None
    output_tokens: int | None = None
    load_ms: float | None = None
    prompt_eval_ms: float | None = None
    eval_ms: float | None = None
    wall_ms: float = 0.0
    cold_start: bool | None = None

    @property
    def inference_ms(self) -> float | None:
        """Prompt + generation time. Model load is excluded and reported separately."""
        if self.prompt_eval_ms is None or self.eval_ms is None:
            return None
        return self.prompt_eval_ms + self.eval_ms


class CheckResult(Strict):
    name: str
    passed: bool
    reason: Reason | None = None
    detail: str = ""


class Validation(Strict):
    passed: bool
    checks: list[CheckResult]

    @property
    def failures(self) -> list[CheckResult]:
        return [c for c in self.checks if not c.passed]


PolicyName = Literal["baseline", "optimized", "calibrated", "small_only", "optimized_full_context", "strong_compact"]
FaultMode = Literal["none", "malformed_small", "tool_error"]


class RunConfig(Strict):
    small_model: str = Field(default="qwen3:4b-instruct", pattern=r"^[A-Za-z0-9._:/-]{1,120}$")
    strong_model: str = Field(default="qwen3:8b", pattern=r"^[A-Za-z0-9._:/-]{1,120}$")
    quality_threshold: float = Field(default=0.7, ge=0.5, le=0.99)
    max_model_calls: int = Field(default=6, ge=0, le=12)
    deadline_s: float = Field(default=240, ge=5, le=900)
    token_budget: int = Field(default=40_000, ge=1_000, le=200_000)
    call_timeout_s: float = Field(default=120, ge=2, le=300)
    num_ctx: int = Field(default=8192, ge=2048, le=32768)
    local_only: Literal[True] = True
    hourly_rate_usd: float | None = Field(default=None, ge=0, le=100)
    fault: FaultMode = "none"


class PolicyTotals(Strict):
    model_calls: int = 0
    small_calls: int = 0
    strong_calls: int = 0
    tool_calls: int = 0
    bypasses: int = 0
    escalations: int = 0
    retries: int = 0
    validation_failures: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    calls_missing_usage: int = 0
    inference_ms: float = 0
    load_ms: float = 0
    cold_starts: int = 0
    tool_ms: float = 0
    wall_ms: float = 0
    policy_blocks: int = 0


class PolicyResult(Strict):
    policy: PolicyName
    status: Literal["completed", "failed", "cancelled"]
    finding: FinalFinding | None
    verification: Validation | None
    totals: PolicyTotals
    diagnosis_bucket: str | None = None
    diagnosis_route: list[str] = []
    error: str | None = None
