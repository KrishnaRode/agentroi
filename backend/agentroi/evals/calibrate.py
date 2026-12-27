"""Measures each diagnosis route on the calibration split and writes a versioned policy artifact.

This is route selection from measured success and cost. No model weights change.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from ..engine.prompts import PROMPT_VERSION
from ..engine.routing import MIN_SAMPLES, CalibrationArtifact, Route, RouteStats, choose_from_stats
from ..fixtures.suites import DEFAULT_SEEDS, reference_for, suite
from ..providers.base import ModelAdapter
from ..schemas import RunConfig, Tier
from .runner import Record, now, run_case, source_hash
from .scoring import wilson

ROUTES: dict[Route, Tier] = {"small_first": Tier.SMALL, "strong": Tier.STRONG}
LOWER_BOUND_Z = 1.0  # about an 84% one-sided bound; small samples cannot support a stricter one


def route_stats(records: list[Record]) -> RouteStats:
    n = len(records)
    wins = sum(r.score.passed for r in records)
    seconds = sum(r.result.totals.inference_ms for r in records) / 1000
    low, high = wilson(wins, n)
    return RouteStats(
        n=n,
        successes=wins,
        smoothed_success=(wins + 1) / (n + 2),
        lower_bound=wilson(wins, n, LOWER_BOUND_Z)[0],
        interval_95=(low, high),
        mean_inference_s=seconds / n,
        inference_s_per_success=seconds / wins if wins else None,
        escalated=sum(r.result.totals.escalations > 0 for r in records),
    )


async def calibrate(
    models: ModelAdapter,
    config: RunConfig,
    traces: Path,
    seed: int | None = None,
    on_record: Callable[[Record, Route], None] = lambda *a: None,
) -> CalibrationArtifact:
    seed = DEFAULT_SEEDS["calibration"] if seed is None else seed
    cases = suite("calibration", seed)
    traces.parent.mkdir(parents=True, exist_ok=True)
    key = f"{source_hash()}:{config.model_dump_json()}:{seed}"
    rows: list[tuple[Route, Record]] = []
    if traces.exists():
        for line in traces.read_text().splitlines():
            d = json.loads(line)
            if d["key"] == key:
                rows.append((d["route"], Record.model_validate(d["record"])))
    done = {(route, r.case_id) for route, r in rows}
    mode = "a" if rows else "w"  # traces from other code or settings are not mixed in
    with traces.open(mode) as fh:
        for i, case in enumerate(cases):
            ref = reference_for(case)
            order: list[Route] = ["small_first", "strong"] if i % 2 else ["strong", "small_first"]
            for route in order:
                if (route, case.case_id) in done:
                    continue
                record = await run_case(case, ref, "optimized", models, config, None, force_tier=ROUTES[route])
                rows.append((route, record))
                fh.write(json.dumps({"key": key, "route": route, "record": record.model_dump(mode="json")}) + "\n")
                fh.flush()
                on_record(record, route)

    grouped: dict[str, dict[Route, list[Record]]] = {}
    for route, r in rows:
        if r.result.diagnosis_bucket:
            grouped.setdefault(r.result.diagnosis_bucket, {}).setdefault(route, []).append(r)
    buckets = {b: {route: route_stats(rs) for route, rs in by.items()} for b, by in sorted(grouped.items())}
    choices, reasons = {}, {}
    for b, stats in buckets.items():
        choices[b], reasons[b], _ = choose_from_stats(stats, config.quality_threshold)
    health = await models.health()
    digest = {m.name: m.digest for m in health.models}
    prints = sorted({r.dataset_fingerprint for _, r in rows})
    return CalibrationArtifact(
        created_at=now(),
        small_model=config.small_model,
        strong_model=config.strong_model,
        model_digests={m: digest.get(m) for m in (config.small_model, config.strong_model)},
        dataset_fingerprint=hashlib.sha256("".join(prints).encode()).hexdigest(),
        dataset_seed=seed,
        case_ids=[c.case_id for c in cases],
        prompt_version=PROMPT_VERSION,
        settings=config.model_dump(),
        quality_threshold=config.quality_threshold,
        min_samples=MIN_SAMPLES,
        buckets=buckets,
        choices=choices,
        choice_reasons=reasons,
        total_inference_s=sum(r.result.totals.inference_ms for _, r in rows) / 1000,
    )
