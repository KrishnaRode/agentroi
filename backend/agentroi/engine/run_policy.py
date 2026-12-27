"""Public entry point of the core. Usable without the API or the UI."""

from __future__ import annotations

import asyncio
from typing import Any

from ..fixtures.generator import Warehouse
from ..providers.base import ModelAdapter
from ..schemas import PolicyName, PolicyResult, RunConfig, Tier
from ..tools.logs import build_registry
from ..tools.registry import ToolRegistry
from .baseline import BaselineRun
from .executor import Emit
from .optimizer import OptimizedRun
from .routing import CalibrationArtifact

DEFAULT_INCIDENT = (
    "Finance reports that gold daily revenue may not match the source order ledger for this week. "
    "Find every affected day, explain the cause from evidence, and recommend a safe next step."
)


async def run_policy(
    policy: PolicyName,
    warehouse: Warehouse,
    models: ModelAdapter,
    config: RunConfig,
    *,
    incident_text: str = DEFAULT_INCIDENT,
    emit: Emit = lambda *a: None,
    cancel: asyncio.Event | None = None,
    artifact: CalibrationArtifact | None = None,
    force_tier: Tier | None = None,
    cache_salt: str = "",
    registry: ToolRegistry | None = None,
) -> PolicyResult:
    common: dict[str, Any] = dict(
        policy=policy,
        incident_id=warehouse.case_id,
        incident_text=incident_text,
        warehouse=warehouse,
        registry=registry or build_registry(),
        models=models,
        config=config,
        emit=emit,
        cancel=cancel or asyncio.Event(),
        cache_salt=cache_salt or warehouse.case_id,
    )
    run = (
        BaselineRun(**common)
        if policy == "baseline"
        else OptimizedRun(artifact=artifact, force_tier=force_tier, **common)
    )
    return await run.execute()
