"""Typed, read-only tool registry. Anything not registered here is denied in code."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..fixtures.generator import Warehouse

MAX_ROWS = 500


class ToolDenied(Exception):
    """The request is not permitted. Never retried."""


class ToolFailed(Exception):
    """The tool was permitted but did not complete."""


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PartitionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    partition: date | None = None


class EvidenceArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_id: str = Field(pattern=r"^(LOG-\d{3}|SCH-\d{2}|(PART|CMP|DUP|MISS)-\d{4}-\d{2}-\d{2})$")


class ToolOutput(BaseModel):
    """`items` always carry an `evidence_id`. `untrusted` marks free text written by outsiders."""

    model_config = ConfigDict(extra="forbid")
    tool: str
    items: list[dict[str, Any]]
    untrusted: bool = False
    truncated: bool = False
    elapsed_ms: float = 0


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]
    fn: Callable[[Warehouse, Any], list[dict[str, Any]]]
    untrusted: bool = False
    permission: str = "read"
    timeout_ms: int = 5_000


class ToolRegistry:
    def __init__(self, specs: list[ToolSpec]):
        self._specs = {s.name: s for s in specs}

    def names(self) -> list[str]:
        return sorted(self._specs)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "name": s.name,
                "description": s.description,
                "permission": s.permission,
                "untrusted_output": s.untrusted,
                "input_schema": s.args.model_json_schema(),
            }
            for s in self._specs.values()
        ]

    def authorize(self, name: str, args: dict[str, Any], allowed: list[str] | None = None) -> BaseModel:
        spec = self._specs.get(name)
        if spec is None:
            raise ToolDenied(f"'{name}' is not a registered tool")
        if allowed is not None and name not in allowed:
            raise ToolDenied(f"'{name}' is not allowed in this step")
        try:
            return spec.args.model_validate(args)
        except ValidationError as e:
            first = e.errors()[0]
            raise ToolDenied(f"invalid arguments for '{name}': {first['msg']}") from e

    def run(
        self, warehouse: Warehouse, name: str, args: dict[str, Any], allowed: list[str] | None = None
    ) -> ToolOutput:
        parsed = self.authorize(name, args, allowed)
        spec = self._specs[name]
        t0 = time.perf_counter()
        try:
            rows = spec.fn(warehouse, parsed)
        except Exception as e:
            raise ToolFailed(f"{name}: {type(e).__name__}: {e}") from e
        elapsed = (time.perf_counter() - t0) * 1000
        if elapsed > spec.timeout_ms:
            raise ToolFailed(f"{name}: exceeded {spec.timeout_ms} ms")
        return ToolOutput(
            tool=name,
            items=rows[:MAX_ROWS],
            untrusted=spec.untrusted,
            truncated=len(rows) > MAX_ROWS,
            elapsed_ms=elapsed,
        )


def rows_as_dicts(warehouse: Warehouse, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    cur = warehouse.con.execute(sql, params or [])
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
