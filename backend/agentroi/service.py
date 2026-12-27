"""Runs comparisons and benchmarks in the background and records their events."""

from __future__ import annotations

import asyncio
import json
import random
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .engine.prompts import PROMPT_VERSION
from .engine.routing import CalibrationArtifact, artifact_matches, load_artifact
from .engine.run_policy import run_policy
from .evals.report import build_report, write_report
from .evals.runner import Record, run_suite, source_hash
from .evals.scoring import EVALUATOR_VERSION, score
from .fixtures.suites import SCENARIO_BY_ID, open_warehouse, reference_for
from .providers.base import ModelAdapter
from .schemas import PolicyName, RunConfig
from .settings import Settings
from .telemetry.events import Event
from .telemetry.store import EventStore


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def utc() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Service:
    def __init__(self, settings: Settings, models: ModelAdapter, store: EventStore):
        self.settings = settings
        self.models = models
        self.store = store
        self.busy: str | None = None  # one job at a time: parallel inference would distort every timing
        self.cancels: dict[str, asyncio.Event] = {}
        self._tasks: set[asyncio.Task] = set()
        store.mark_interrupted()

    # ------------------------------------------------------------ shared

    def artifact(self) -> CalibrationArtifact | None:
        return load_artifact(self.settings.benchmarks_dir / "calibration" / "route-policy.json")

    async def _check(self, policies: list[PolicyName], config: RunConfig) -> CalibrationArtifact | None:
        if self.busy:
            raise ApiError(409, "busy", "Another run is in progress. Wait for it or cancel it first.")
        health = await self.models.health()
        if not health.reachable:
            raise ApiError(503, "ollama_unavailable", health.detail)
        have = {m.name for m in health.models} | {m.name.removesuffix(":latest") for m in health.models}
        for model in (config.small_model, config.strong_model):
            if model not in have:
                raise ApiError(409, "missing_model", f"Model '{model}' is not installed. Run: ollama pull {model}")
        artifact = self.artifact()
        if "calibrated" in policies and not artifact_matches(artifact, config, PROMPT_VERSION):
            raise ApiError(
                409, "not_calibrated", "No calibration matches these models and settings. Run: agentroi calibrate"
            )
        if self.busy:  # another request may have started while health was checked
            raise ApiError(409, "busy", "Another run is in progress. Wait for it or cancel it first.")
        return artifact

    def _spawn(self, job_id: str, coro: Any) -> None:
        self.busy = job_id
        self.cancels[job_id] = asyncio.Event()

        async def guarded() -> None:
            try:
                await coro
            finally:
                self.busy = None
                self.cancels.pop(job_id, None)

        task = asyncio.create_task(guarded())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def cancel(self, job_id: str) -> None:
        if job_id not in self.cancels:
            raise ApiError(409, "not_running", "That run is not in progress.")
        self.cancels[job_id].set()

    async def shutdown(self) -> None:
        for c in self.cancels.values():
            c.set()
        if self._tasks:
            await asyncio.wait(self._tasks, timeout=5)

    # ------------------------------------------------------------ comparisons

    def run(self, run_id: str) -> dict[str, Any]:
        body = self.store.get_run(run_id)
        if body is None or body.get("kind") != "run":
            raise ApiError(404, "not_found", "No such run.")
        return body

    async def start_run(self, scenario_id: str, policies: list[PolicyName], config: RunConfig) -> dict[str, Any]:
        if scenario_id not in SCENARIO_BY_ID:
            raise ApiError(404, "unknown_scenario", f"No scenario called '{scenario_id}'.")
        artifact = await self._check(policies, config)
        run_id = f"run_{secrets.token_hex(6)}"
        order = list(policies)
        random.shuffle(order)
        body = {
            "id": run_id,
            "kind": "run",
            "scenario_id": scenario_id,
            "policies": policies,
            "order": order,
            "config": config.model_dump(),
            "created_at": utc(),
            "prompt_version": PROMPT_VERSION,
            "evaluator_version": EVALUATOR_VERSION,
            "source_sha256": source_hash(),
        }
        self._save(body, "running")
        self._spawn(run_id, self._compare(body, order, config, artifact))
        return {**body, "status": "running"}

    async def retry(self, run_id: str, policy: PolicyName) -> dict[str, Any]:
        """Runs one side again and leaves the other side's result alone."""
        body = self.run(run_id)
        if policy not in body["policies"]:
            raise ApiError(400, "bad_policy", "That policy is not part of this run.")
        config = RunConfig.model_validate(body["config"])
        artifact = await self._check([policy], config)
        status = body.pop("status")
        assert status != "running"
        self._save(body, "running")
        self._spawn(run_id, self._compare(body, [policy], config, artifact))
        return {**body, "status": "running"}

    def _save(self, body: dict[str, Any], status: str) -> None:
        self.store.save_run(body["id"], "run", body["created_at"], status, body)

    async def _compare(
        self, body: dict[str, Any], order: list[PolicyName], config: RunConfig, artifact: CalibrationArtifact | None
    ) -> None:
        run_id = body["id"]
        cancel = self.cancels[run_id]
        seq = self.store.last_seq(run_id)

        def emit(type_: str, policy: PolicyName | None, step: str | None, payload: dict[str, Any]) -> None:
            nonlocal seq
            seq += 1
            clean = json.loads(json.dumps(payload, default=str))
            self.store.append(
                Event(run_id=run_id, seq=seq, type=type_, policy=policy, step_id=step, payload=clean)  # type: ignore[arg-type]
            )

        status = "completed"
        try:
            emit("run_started", None, None, {"scenario_id": body["scenario_id"], "order": order})
            spec = SCENARIO_BY_ID[body["scenario_id"]].spec
            for policy in order:
                if cancel.is_set():
                    break
                warehouse = open_warehouse(spec)
                try:
                    result = await run_policy(
                        policy, warehouse, self.models, config,
                        emit=emit, cancel=cancel, artifact=artifact, cache_salt=f"{run_id}:{seq}",
                    )  # fmt: skip
                finally:
                    warehouse.close()
                # The reference is opened only after the policy has finished.
                if result.status != "cancelled":
                    emit("evaluated", policy, None, {"score": score(result, reference_for(spec)).model_dump()})
            if cancel.is_set():
                status = "cancelled"
                emit("run_cancelled", None, None, {})
            else:
                emit("run_completed", None, None, {})
        except Exception as e:
            status = "failed"
            emit("run_failed", None, None, {"error": f"{type(e).__name__}: {e}"})
        finally:
            self._save(body, status)

    def export(self, run_id: str) -> dict[str, Any]:
        return {
            "format": "agentroi-run/1",
            "exported_at": utc(),
            "run": self.run(run_id),
            "events": [e.model_dump() for e in self.store.events(run_id)],
        }

    # ------------------------------------------------------------ replays

    def _replay_files(self) -> dict[str, Path]:
        return {p.stem: p for p in sorted((self.settings.benchmarks_dir / "replays").glob("*.json"))}

    def replays(self) -> list[dict[str, Any]]:
        return [{"id": k, "run": json.loads(p.read_text())["run"]} for k, p in self._replay_files().items()]

    def replay(self, replay_id: str) -> dict[str, Any]:
        path = self._replay_files().get(replay_id)  # a lookup, so a crafted ID cannot reach other files
        if path is None:
            raise ApiError(404, "not_found", "No such replay.")
        return json.loads(path.read_text())

    # ------------------------------------------------------------ benchmarks

    def _bench_dirs(self) -> dict[str, Path]:
        roots = [self.settings.benchmarks_dir / "reports", self.settings.data_dir / "benchmarks"]
        return {p.parent.name: p.parent for root in roots for p in sorted(root.glob("*/manifest.json"))}

    async def start_benchmark(
        self, split: str, policies: list[PolicyName], limit: int | None, config: RunConfig
    ) -> dict[str, Any]:
        artifact = await self._check(policies, config)
        bench_id = f"bench_{secrets.token_hex(6)}"
        out = self.settings.data_dir / "benchmarks" / bench_id
        body: dict[str, Any] = {
            "id": bench_id,
            "kind": "benchmark",
            "created_at": utc(),
            "split": split,
            "policies": policies,
            "done": 0,
            "total": None,
            "last": None,
        }
        save = lambda status: self.store.save_run(bench_id, "benchmark", body["created_at"], status, body)  # noqa: E731
        save("running")

        def on_record(r: Record, i: int, total: int) -> None:
            body.update(done=i, total=total, last=f"{r.case_id} {r.policy}: {'pass' if r.score.passed else 'fail'}")
            save("running")

        async def job() -> None:
            cancel = self.cancels[bench_id]
            status = "failed"
            try:
                manifest, records = await run_suite(
                    out, split, policies, self.models, config, artifact, limit=limit, on_record=on_record,
                    should_stop=cancel.is_set,
                )  # fmt: skip
                write_report(out, manifest, records)
                status = "cancelled" if cancel.is_set() else "completed"
            except Exception as e:
                body["error"] = f"{type(e).__name__}: {e}"
            finally:
                save(status)

        self._spawn(bench_id, job())
        return {**body, "status": "running"}

    def benchmarks(self) -> list[dict[str, Any]]:
        out = []
        for key, d in self._bench_dirs().items():
            m = json.loads((d / "manifest.json").read_text())
            out.append({"id": key, "created_at": m["created_at"], "split": m["split"], "cases": len(m["case_ids"])})
        return sorted(out, key=lambda x: x["created_at"], reverse=True)

    def benchmark(self, bench_id: str) -> dict[str, Any]:
        live = self.store.get_run(bench_id)
        if live and live.get("kind") == "benchmark":
            return live
        if bench_id in self._bench_dirs():
            return {"id": bench_id, "kind": "benchmark", "status": "completed"}
        raise ApiError(404, "not_found", "No such benchmark.")

    def benchmark_report(self, bench_id: str) -> dict[str, Any]:
        d = self._bench_dirs().get(bench_id)
        if d is None or not (d / "records.jsonl").exists():
            raise ApiError(404, "not_found", "No results for that benchmark yet.")
        records = [Record.model_validate_json(x) for x in (d / "records.jsonl").read_text().splitlines() if x]
        return build_report(json.loads((d / "manifest.json").read_text()), records)
