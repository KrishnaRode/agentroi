"""Local HTTP API. Binds to loopback; see `agentroi serve`."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .engine.executor import STEPS
from .engine.prompts import PROMPT_VERSION
from .engine.routing import artifact_matches
from .evals.report import to_csv, to_markdown
from .fixtures.suites import DEFAULT_SEEDS, SCENARIOS, suite
from .providers.base import ModelAdapter
from .providers.ollama import OllamaAdapter
from .schemas import PolicyName, RunConfig, Strict
from .service import ApiError, Service
from .settings import Settings, load_settings
from .telemetry.store import EventStore
from .tools.logs import build_registry


class RunRequest(Strict):
    scenario_id: str = Field(max_length=40)
    policies: list[PolicyName] = Field(default=["baseline", "optimized"], min_length=1, max_length=2)
    config: RunConfig | None = None


class RetryRequest(Strict):
    policy: PolicyName


class BenchmarkRequest(Strict):
    split: Literal["calibration", "holdout"] = "holdout"
    policies: list[PolicyName] = Field(default=["baseline", "optimized"], min_length=1, max_length=5)
    limit: int | None = Field(default=6, ge=1, le=100)
    config: RunConfig | None = None


def create_app(settings: Settings | None = None, models: ModelAdapter | None = None) -> FastAPI:
    cfg = settings or load_settings()
    adapter = models or OllamaAdapter(cfg.ollama_base_url)
    service = Service(cfg, adapter, EventStore(cfg.data_dir / "agentroi.sqlite"))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await service.shutdown()

    app = FastAPI(title="AgentROI", version=__version__, lifespan=lifespan)
    app.state.service = service
    app.add_middleware(
        CORSMiddleware, allow_origins=list(cfg.frontend_origins), allow_methods=["GET", "POST"], allow_headers=["*"]
    )
    # Together these stop a web page elsewhere from driving the local API through the browser.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    def error(status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse({"error": {"code": code, "message": message}}, status)

    @app.middleware("http")
    async def same_origin_writes(request: Request, call_next: Any) -> Any:
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and origin not in cfg.frontend_origins:
            return error(403, "forbidden_origin", "Requests from this origin are not accepted.")
        return await call_next(request)

    @app.exception_handler(ApiError)
    async def on_api_error(_: Request, e: ApiError) -> JSONResponse:
        return error(e.status, e.code, e.message)

    @app.exception_handler(RequestValidationError)
    async def on_invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0]
        return error(422, "invalid_request", f"{'.'.join(map(str, first['loc']))}: {first['msg']}")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "busy": service.busy}

    @app.get("/api/models")
    async def models_() -> dict[str, Any]:
        h = await adapter.health()
        config = cfg.default_config()
        artifact = service.artifact()
        return {
            **h.model_dump(),
            "defaults": config.model_dump(),
            "calibration": {
                "available": artifact is not None,
                "matches_defaults": artifact_matches(artifact, config, PROMPT_VERSION),
                "artifact": artifact.model_dump() if artifact else None,
            },
        }

    @app.get("/api/scenarios")
    async def scenarios() -> dict[str, Any]:
        return {
            "scenarios": [
                {"id": s.id, "label": s.label, "difficulty": s.difficulty, "title": s.title, "summary": s.summary}
                for s in SCENARIOS
            ],
            "tools": build_registry().describe(),
            "steps": [s.model_dump() for s in STEPS.values()],
            "suites": {k: len(suite(k)) for k in DEFAULT_SEEDS},
        }

    @app.post("/api/runs", status_code=201)
    async def start_run(body: RunRequest) -> dict[str, Any]:
        return await service.start_run(body.scenario_id, body.policies, body.config or cfg.default_config())

    @app.get("/api/runs")
    async def runs() -> list[dict[str, Any]]:
        return service.store.list_runs("run")

    @app.get("/api/runs/{run_id}")
    async def run(run_id: str) -> dict[str, Any]:
        return service.run(run_id)

    @app.get("/api/runs/{run_id}/export")
    async def export(run_id: str) -> dict[str, Any]:
        return service.export(run_id)

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel(run_id: str) -> dict[str, str]:
        service.cancel(run_id)
        return {"status": "cancelling"}

    @app.post("/api/runs/{run_id}/retry")
    async def retry(run_id: str, body: RetryRequest) -> dict[str, Any]:
        return await service.retry(run_id, body.policy)

    @app.get("/api/runs/{run_id}/events")
    async def events(
        run_id: str,
        request: Request,
        after: Annotated[int, Query(ge=0)] = 0,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> StreamingResponse:
        service.run(run_id)
        start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

        async def stream() -> AsyncIterator[str]:
            seen, idle = start, 0.0
            while not await request.is_disconnected():
                # Read the status first: events written before it changed are then certain to be sent.
                active = service.busy == run_id
                batch = service.store.events(run_id, seen)
                for e in batch:
                    seen = e.seq
                    yield f"id: {e.seq}\ndata: {e.model_dump_json()}\n\n"
                if not batch and not active:
                    yield "event: end\ndata: {}\n\n"
                    return
                idle = 0.0 if batch else idle + 0.1
                if idle >= 10:
                    idle = 0.0
                    yield ": keep-alive\n\n"
                await asyncio.sleep(0.1)

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        )

    @app.get("/api/replays")
    async def replays() -> list[dict[str, Any]]:
        return service.replays()

    @app.get("/api/replays/{replay_id}")
    async def replay(replay_id: str) -> dict[str, Any]:
        return service.replay(replay_id)

    @app.post("/api/benchmarks", status_code=201)
    async def start_benchmark(body: BenchmarkRequest) -> dict[str, Any]:
        policies = list(dict.fromkeys(body.policies))
        return await service.start_benchmark(body.split, policies, body.limit, body.config or cfg.default_config())

    @app.get("/api/benchmarks")
    async def benchmarks() -> list[dict[str, Any]]:
        return service.benchmarks()

    @app.get("/api/benchmarks/{bench_id}")
    async def benchmark(bench_id: str) -> dict[str, Any]:
        return service.benchmark(bench_id)

    @app.post("/api/benchmarks/{bench_id}/cancel")
    async def cancel_benchmark(bench_id: str) -> dict[str, str]:
        service.cancel(bench_id)
        return {"status": "cancelling"}

    @app.get("/api/benchmarks/{bench_id}/report", response_model=None)
    async def report(bench_id: str, format: Literal["json", "csv", "md"] = "json") -> Any:
        data = service.benchmark_report(bench_id)
        if format == "json":
            return data
        text, kind = (to_csv(data), "text/csv") if format == "csv" else (to_markdown(data), "text/markdown")
        name = f"agentroi-{bench_id}.{format}"
        return PlainTextResponse(
            text, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}"'}
        )

    return app
