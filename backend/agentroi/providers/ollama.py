"""Ollama adapter. Token counts and durations are whatever Ollama reports, or None."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any

import httpx

from ..schemas import Usage
from .base import Health, ModelError, ModelInfo, ModelResponse

MAX_OUTPUT_TOKENS = 900
COLD_LOAD_MS = 500  # a loaded model reports tens of milliseconds here


def _ms(data: dict[str, Any], key: str) -> float | None:
    value = data.get(key)
    return value / 1e6 if isinstance(value, (int, float)) else None


def usage_from(data: dict[str, Any], wall_ms: float) -> Usage:
    load = _ms(data, "load_duration")
    return Usage(
        prompt_tokens=data.get("prompt_eval_count"),
        output_tokens=data.get("eval_count"),
        load_ms=load,
        prompt_eval_ms=_ms(data, "prompt_eval_duration"),
        eval_ms=_ms(data, "eval_duration"),
        wall_ms=wall_ms,
        cold_start=None if load is None else load > COLD_LOAD_MS,
    )


class OllamaAdapter:
    name = "ollama"

    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url
        self._transport = transport
        self._caps: dict[str, tuple[list[str], int | None]] = {}

    def _client(self, timeout: float) -> httpx.AsyncClient:
        # trust_env=False: a proxy variable must not route local prompts off the machine.
        return httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=self._transport, trust_env=False)

    async def _capabilities(self, client: httpx.AsyncClient, model: str) -> tuple[list[str], int | None]:
        if model not in self._caps:
            r = await client.post("/api/show", json={"model": model})
            if r.status_code == 404:
                raise ModelError("missing_model", f"Model '{model}' is not installed. Run: ollama pull {model}")
            r.raise_for_status()
            body = r.json()
            ctx = next((v for k, v in (body.get("model_info") or {}).items() if k.endswith(".context_length")), None)
            self._caps[model] = (body.get("capabilities") or [], ctx)
        return self._caps[model]

    async def health(self) -> Health:
        try:
            async with self._client(4) as c:
                version = (await c.get("/api/version")).json().get("version")
                models = []
                for m in (await c.get("/api/tags")).json().get("models", []):
                    d = m.get("details") or {}
                    try:
                        caps, ctx = await self._capabilities(c, m["name"])
                    except (ModelError, httpx.HTTPError):
                        caps, ctx = [], None
                    models.append(
                        ModelInfo(
                            name=m["name"],
                            size_bytes=m.get("size"),
                            parameter_size=d.get("parameter_size"),
                            quantization=d.get("quantization_level"),
                            digest=m.get("digest"),
                            context_length=ctx,
                            capabilities=caps,
                        )
                    )
                return Health(reachable=True, version=version, models=models)
        except (httpx.HTTPError, ValueError):
            return Health(reachable=False, detail="Ollama is not running. Start it with: ollama serve")

    async def chat(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        num_ctx: int,
        timeout_s: float,
        cancel: asyncio.Event,
        on_progress: Callable[[int], None] | None = None,
    ) -> ModelResponse:
        t0 = time.perf_counter()

        def wall() -> float:
            return (time.perf_counter() - t0) * 1000

        call = asyncio.create_task(self._stream(model, system, user, schema, num_ctx, on_progress))
        stop = asyncio.create_task(cancel.wait())
        try:
            await asyncio.wait({call, stop}, timeout=timeout_s, return_when=asyncio.FIRST_COMPLETED)
            if call.done():
                text, final = call.result()
                return ModelResponse(
                    text=text,
                    usage=usage_from(final, wall()),
                    model=model,
                    done_reason=final.get("done_reason"),
                )
            if cancel.is_set():
                raise ModelError("cancelled", "Run cancelled", wall())
            raise ModelError("timeout", f"{model} did not finish within {timeout_s:.0f} s", wall())
        except httpx.ConnectError as e:
            raise ModelError("unavailable", "Ollama is not running. Start it with: ollama serve", wall()) from e
        except (httpx.HTTPError, ValueError) as e:
            raise ModelError("provider", f"Ollama error: {e}", wall()) from e
        finally:
            # Closing the stream makes Ollama stop generating.
            for task in (call, stop):
                task.cancel()
            await asyncio.gather(call, stop, return_exceptions=True)

    async def _stream(
        self,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        num_ctx: int,
        on_progress: Callable[[int], None] | None,
    ) -> tuple[str, dict[str, Any]]:
        async with self._client(None) as client:  # type: ignore[arg-type]
            caps, _ = await self._capabilities(client, model)
            body: dict[str, Any] = {
                "model": model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "format": schema,
                "stream": True,
                "keep_alive": "15m",
                "options": {
                    "temperature": 0,
                    "seed": 7,
                    "num_ctx": num_ctx,
                    "num_predict": MAX_OUTPUT_TOKENS,
                },
            }
            if "thinking" in caps:
                body["think"] = False
            parts: list[str] = []
            async with client.stream("POST", "/api/chat", json=body) as r:
                if r.status_code != 200:
                    raise ValueError(f"HTTP {r.status_code}: {(await r.aread())[:200]!r}")
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if data.get("error"):
                        raise ValueError(str(data["error"]))
                    piece = (data.get("message") or {}).get("content", "")
                    if piece:
                        parts.append(piece)
                        if on_progress and len(parts) % 10 == 0:
                            on_progress(len(parts))
                    if data.get("done"):
                        return "".join(parts), data
            raise ValueError("stream ended before the final message")
