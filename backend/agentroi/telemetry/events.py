"""Event contract. The UI and the exports are both built from these and nothing else."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..schemas import PolicyName

EventType = Literal[
    "run_started",
    "step_started",
    "route_selected",
    "context_prepared",
    "tool_started",
    "tool_completed",
    "tool_failed",
    "model_started",
    "model_progress",
    "model_completed",
    "model_failed",
    "validation_passed",
    "validation_failed",
    "escalation",
    "policy_blocked",
    "guardrail_probe",
    "fault_injected",
    "budget_exhausted",
    "step_completed",
    "run_completed",
    "run_failed",
    "run_cancelled",
    "evaluated",
]


class Event(BaseModel):
    run_id: str
    seq: int
    type: EventType
    policy: PolicyName | None = None
    step_id: str | None = None
    ts: str = Field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="milliseconds"))
    payload: dict[str, Any] = {}


TERMINAL = {"run_completed", "run_failed", "run_cancelled"}
