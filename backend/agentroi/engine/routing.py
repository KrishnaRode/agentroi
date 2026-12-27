"""Route selection from features that are known before any model runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from ..schemas import Discrepancy, Reason, RunConfig, Tier

Route = Literal["small_first", "strong"]
CONTESTED_AT = 3
MIN_SAMPLES = 5


def workload_bucket(unresolved: list[Discrepancy], candidate_count: int) -> str:
    """`multi`, or `<signal>|clear` / `<signal>|contested` by how many log lines compete to explain it."""
    if len(unresolved) > 1:
        return "multi"
    level = "contested" if candidate_count >= CONTESTED_AT else "clear"
    return f"{unresolved[0].signal.value}|{level}"


class RouteStats(BaseModel):
    n: int
    successes: int
    smoothed_success: float
    lower_bound: float
    interval_95: tuple[float, float]
    mean_inference_s: float
    inference_s_per_success: float | None
    escalated: int = 0


class CalibrationArtifact(BaseModel):
    version: int = 1
    created_at: str
    small_model: str
    strong_model: str
    model_digests: dict[str, str | None] = {}
    dataset_fingerprint: str
    dataset_seed: int
    case_ids: list[str]
    prompt_version: str
    settings: dict[str, Any]
    quality_threshold: float
    min_samples: int
    buckets: dict[str, dict[Route, RouteStats]]
    choices: dict[str, Route]
    choice_reasons: dict[str, str]
    total_inference_s: float


def choose_from_stats(
    stats: dict[Route, RouteStats], threshold: float, min_samples: int = MIN_SAMPLES
) -> tuple[Route, str, bool]:
    """Cheapest route per verified success among routes that are good enough. Else the strong model.

    The third value says whether the choice rests on sufficient measurements.
    """
    eligible = {
        r: s
        for r, s in stats.items()
        if s.n >= min_samples and s.lower_bound >= threshold and s.inference_s_per_success is not None
    }
    if not eligible:
        return "strong", f"no route reached a lower bound of {threshold:.2f} with n>={min_samples}", False
    best = min(eligible, key=lambda r: eligible[r].inference_s_per_success or 0)
    s = eligible[best]
    return (
        best,
        f"{s.successes}/{s.n} correct in calibration, {s.inference_s_per_success:.1f} s inference per success",
        True,
    )


def load_artifact(path: Path) -> CalibrationArtifact | None:
    if not path.exists():
        return None
    return CalibrationArtifact.model_validate(json.loads(path.read_text()))


def artifact_matches(a: CalibrationArtifact | None, config: RunConfig, prompt_version: str) -> bool:
    """Measurements only transfer to the same models, prompts and context size."""
    return (
        a is not None
        and a.small_model == config.small_model
        and a.strong_model == config.strong_model
        and a.prompt_version == prompt_version
        and a.settings.get("num_ctx") == config.num_ctx
    )


def select_diagnosis_route(
    policy: str,
    bucket: str,
    config: RunConfig,
    artifact: CalibrationArtifact | None,
) -> tuple[Tier, list[Reason], list[dict[str, Any]]]:
    """Returns the first tier to try, why, and what was considered."""
    if policy == "small_only":
        return Tier.SMALL, [Reason.SMALL_ONLY_ABLATION], []
    if policy == "strong_compact":
        return Tier.STRONG, [Reason.STRONG_ONLY_ABLATION], []
    summary: list[dict[str, Any]]
    if policy == "calibrated":
        stats = artifact.buckets.get(bucket) if artifact else None
        if not stats:
            return Tier.STRONG, [Reason.CALIBRATION_INSUFFICIENT], []
        route, _, sufficient = choose_from_stats(stats, config.quality_threshold)
        summary = [
            {
                "route": r,
                "n": s.n,
                "successes": s.successes,
                "lower_bound": round(s.lower_bound, 3),
                "inference_s_per_success": s.inference_s_per_success,
                "chosen": r == route,
            }
            for r, s in stats.items()
        ]
        reason = Reason.CALIBRATED_ROUTE if sufficient else Reason.CALIBRATION_INSUFFICIENT
        return (Tier.SMALL if route == "small_first" else Tier.STRONG), [reason], summary
    # Uncalibrated heuristic: one gap with few competing explanations goes to the small model.
    simple = bucket.endswith("|clear")
    summary = [
        {
            "route": "small_first",
            "chosen": simple,
            "rule": "one unexplained gap, fewer than 3 candidate lines",
        },
        {"route": "strong", "chosen": not simple, "rule": "several gaps, or 3+ competing lines"},
    ]
    if simple:
        return Tier.SMALL, [Reason.SMALL_MODEL_ELIGIBLE], summary
    return Tier.STRONG, [Reason.HIGH_COMPLEXITY], summary
