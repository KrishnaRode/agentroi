"""Real inference through Ollama. Run with: uv run pytest -m live"""

import asyncio

import pytest
from conftest import CONFIG

from agentroi.engine.run_policy import run_policy
from agentroi.evals.scoring import score
from agentroi.fixtures.suites import SCENARIO_BY_ID, open_warehouse, reference_for
from agentroi.providers.ollama import OllamaAdapter


@pytest.mark.live
@pytest.mark.parametrize("policy", ["baseline", "optimized"])
def test_both_policies_solve_the_demo_incident(policy):
    spec = SCENARIO_BY_ID["ambiguous"].spec
    r = asyncio.run(run_policy(policy, open_warehouse(spec), OllamaAdapter("http://127.0.0.1:11434"), CONFIG))
    assert r.totals.model_calls > 0 and r.totals.prompt_tokens > 0
    assert score(r, reference_for(spec)).passed
