"""Hard limits, enforced in code. No model output can change them."""

from __future__ import annotations

import time

from ..schemas import RunConfig, Usage


class BudgetExhausted(Exception):
    pass


class Budget:
    def __init__(self, config: RunConfig):
        self.config = config
        self.calls = 0
        self.tokens = 0
        self._t0 = time.monotonic()

    def seconds_left(self) -> float:
        return self.config.deadline_s - (time.monotonic() - self._t0)

    def remaining(self) -> dict[str, float]:
        return {
            "model_calls": self.config.max_model_calls - self.calls,
            "tokens": self.config.token_budget - self.tokens,
            "seconds": round(self.seconds_left(), 1),
        }

    def reserve_call(self, estimated_tokens: int) -> float:
        """Check every limit before a model call. Returns the timeout that call may use."""
        if self.calls >= self.config.max_model_calls:
            raise BudgetExhausted(f"model call limit of {self.config.max_model_calls} reached")
        if self.tokens + estimated_tokens > self.config.token_budget:
            raise BudgetExhausted(f"token budget of {self.config.token_budget} would be exceeded")
        left = self.seconds_left()
        if left <= 1:
            raise BudgetExhausted(f"deadline of {self.config.deadline_s:.0f} s reached")
        self.calls += 1
        return min(left, self.config.call_timeout_s)

    def record(self, usage: Usage) -> None:
        self.tokens += (usage.prompt_tokens or 0) + (usage.output_tokens or 0)
