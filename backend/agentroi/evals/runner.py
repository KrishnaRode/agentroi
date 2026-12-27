"""Runs policies over a suite, one at a time, appending each result to disk as it finishes."""

from __future__ import annotations

import hashlib
import json
import platform
import random
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .. import __version__
from ..engine.prompts import PROMPT_VERSION
from ..engine.routing import CalibrationArtifact
from ..engine.run_policy import run_policy
from ..fixtures.generator import GENERATOR_VERSION, CaseSpec, Reference
from ..fixtures.suites import DEFAULT_SEEDS, open_warehouse, reference_for, suite
from ..providers.base import ModelAdapter
from ..schemas import PolicyName, PolicyResult, RunConfig
from ..settings import REPO_ROOT
from .scoring import EVALUATOR_VERSION, Score, score

ALL_POLICIES: list[PolicyName] = [
    "baseline", "optimized", "calibrated", "small_only", "optimized_full_context", "strong_compact",
]  # fmt: skip


class Record(BaseModel):
    case_id: str
    policy: PolicyName
    repetition: int
    position: int  # order within the case, to show that no policy always ran first
    dataset_fingerprint: str
    started_at: str
    result: PolicyResult
    score: Score


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# Files that cannot change a measured result: serving, printing, storage and report layout.
_NOT_MEASURED = {"api.py", "service.py", "cli.py", "settings.py", "store.py", "events.py", "report.py", "suites.py"}


def source_hash() -> str:
    """Identifies the code that can affect a result, with or without a git commit."""
    h = hashlib.sha256()
    for f in sorted((REPO_ROOT / "backend" / "agentroi").rglob("*.py")):
        if f.name in _NOT_MEASURED:
            continue
        h.update(str(f.relative_to(REPO_ROOT)).encode() + f.read_bytes())
    return h.hexdigest()[:16]


def git_state() -> dict[str, Any]:
    def git(*args: str) -> str | None:
        try:
            r = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout.strip() if r.returncode == 0 else None

    commit = git("rev-parse", "HEAD")
    return {"commit": commit, "dirty": bool(git("status", "--porcelain")) if commit else None}


def hardware() -> dict[str, Any]:
    info: dict[str, Any] = {
        "os": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
    }
    if platform.system() == "Darwin":
        for key, name in {"machdep.cpu.brand_string": "cpu", "hw.memsize": "memory_bytes"}.items():
            try:
                info[name] = subprocess.check_output(["sysctl", "-n", key], text=True, timeout=5).strip()
            except (OSError, subprocess.SubprocessError):
                info[name] = None
    return info


async def build_manifest(
    split: str, seed: int, cases: list[CaseSpec], policies: list[PolicyName], reps: int, models: ModelAdapter,
    config: RunConfig, artifact: CalibrationArtifact | None,
) -> dict[str, Any]:  # fmt: skip
    health = await models.health()
    used = {config.small_model, config.strong_model}
    return {
        "created_at": now(),
        "agentroi_version": __version__,
        "git": git_state(),
        "source_sha256": source_hash(),
        "hardware": hardware(),
        "provider": models.name,
        "provider_version": health.version,
        "models": [m.model_dump() for m in health.models if m.name in used],
        "config": config.model_dump(),
        "prompt_version": PROMPT_VERSION,
        "evaluator_version": EVALUATOR_VERSION,
        "generator_version": GENERATOR_VERSION,
        "split": split,
        "seed": seed,
        "case_ids": [c.case_id for c in cases],
        "suite_size": len(suite(split, seed)),
        "policies": policies,
        "repetitions": reps,
        "execution": "sequential, policy order shuffled per case, prompt cache defeated per call",
        "calibration_created_at": artifact.created_at if artifact else None,
    }


async def run_suite(
    out: Path,
    split: str,
    policies: list[PolicyName],
    models: ModelAdapter,
    config: RunConfig,
    artifact: CalibrationArtifact | None = None,
    seed: int | None = None,
    limit: int | None = None,
    reps: int = 1,
    on_record: Callable[[Record, int, int], None] = lambda *a: None,
    should_stop: Callable[[], bool] = lambda: False,
) -> tuple[dict[str, Any], list[Record]]:
    """Resumable: results already in `out` are kept if they came from the same code and settings."""
    seed = DEFAULT_SEEDS[split] if seed is None else seed
    cases = suite(split, seed)[:limit]
    manifest = await build_manifest(split, seed, cases, policies, reps, models, config, artifact)
    out.mkdir(parents=True, exist_ok=True)
    manifest_path, records_path = out / "manifest.json", out / "records.jsonl"
    records: list[Record] = []
    if manifest_path.exists() and records_path.exists():
        old = json.loads(manifest_path.read_text())
        same = ("source_sha256", "config", "seed", "split", "prompt_version", "calibration_created_at")
        changed = [k for k in same if old.get(k) != manifest[k]]
        if changed:
            raise SystemExit(f"{out} holds results from a different setup ({', '.join(changed)}). Use a new --out.")
        manifest["created_at"] = old["created_at"]
        records = [Record.model_validate_json(x) for x in records_path.read_text().splitlines() if x]
    manifest_path.write_text(json.dumps(manifest, indent=2))

    done = {(r.case_id, r.policy, r.repetition) for r in records}
    total = len(cases) * len(policies) * reps
    with records_path.open("a") as fh:
        for rep in range(reps):
            for case in cases:
                ref = reference_for(case)
                order = list(policies)
                random.Random(f"{case.case_id}:{rep}").shuffle(order)
                for position, policy in enumerate(order):
                    if (case.case_id, policy, rep) in done:
                        continue
                    if should_stop():
                        return manifest, records
                    record = await run_case(case, ref, policy, models, config, artifact, rep, position)
                    records.append(record)
                    fh.write(record.model_dump_json() + "\n")
                    fh.flush()
                    on_record(record, len(records), total)
    return manifest, records


async def run_case(
    case: CaseSpec, ref: Reference, policy: PolicyName, models: ModelAdapter, config: RunConfig,
    artifact: CalibrationArtifact | None, rep: int = 0, position: int = 0, **kw: Any,
) -> Record:  # fmt: skip
    warehouse = open_warehouse(case)
    started = now()
    try:
        result = await run_policy(
            policy, warehouse, models, config, artifact=artifact, cache_salt=f"{case.case_id}:{rep}", **kw
        )
    finally:
        warehouse.close()
    return Record(
        case_id=case.case_id,
        policy=policy,
        repetition=rep,
        position=position,
        dataset_fingerprint=warehouse.fingerprint,
        started_at=started,
        result=result,
        score=score(result, ref),
    )
