"""Provider-neutral model interface."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from ..schemas import Usage

ErrorKind = Literal["unavailable", "missing_model", "timeout", "cancelled", "provider"]


class ModelError(Exception):
    def __init__(self, kind: ErrorKind, message: str, wall_ms: float = 0.0):
        super().__init__(message)
        self.kind = kind
        self.wall_ms = wall_ms


class ModelResponse(BaseModel):
    text: str
    usage: Usage
    model: str
    done_reason: str | None = None


class ModelInfo(BaseModel):
    name: str
    size_bytes: int | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    digest: str | None = None
    context_length: int | None = None
    capabilities: list[str] = []


class Health(BaseModel):
    reachable: bool
    version: str | None = None
    detail: str = ""
    models: list[ModelInfo] = []


class ModelAdapter(Protocol):
    name: str

    async def health(self) -> Health: ...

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
    ) -> ModelResponse: ...
