import asyncio
import json

import httpx
import pytest

from agentroi.providers.base import ModelError
from agentroi.providers.ollama import OllamaAdapter
from agentroi.settings import load_settings


def chat(handler, timeout=5.0, cancel_after=None):
    async def go():
        cancel = asyncio.Event()
        if cancel_after:
            asyncio.get_running_loop().call_later(cancel_after, cancel.set)
        a = OllamaAdapter("http://127.0.0.1:11434", httpx.MockTransport(handler))
        return await a.chat(model="m", system="s", user="u", schema={}, num_ctx=2048, timeout_s=timeout, cancel=cancel)

    return asyncio.run(go())


def server(final, caps=("completion",), seen=None):
    async def handler(req):
        if req.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": list(caps)})
        if seen is not None:
            seen.append(json.loads(req.content))
        lines = [{"message": {"content": "{}"}}, {"done": True, **final}]
        return httpx.Response(200, text="\n".join(map(json.dumps, lines)))

    return handler


def test_reported_usage_is_kept_and_missing_usage_is_null():
    r = chat(server({"prompt_eval_count": 7, "eval_count": 3, "load_duration": 2_000_000_000,
                     "prompt_eval_duration": 1_000_000, "eval_duration": 2_000_000}))  # fmt: skip
    assert (r.usage.prompt_tokens, r.usage.output_tokens, r.usage.inference_ms) == (7, 3, 3.0)
    assert r.usage.cold_start is True
    r = chat(server({}))
    assert r.usage.prompt_tokens is None and r.usage.inference_ms is None and r.usage.cold_start is None


def test_thinking_is_disabled_only_where_supported():
    seen = []
    chat(server({}, ("completion", "thinking"), seen))
    chat(server({}, ("completion",), seen))
    assert seen[0]["think"] is False and "think" not in seen[1]


async def slow(req):
    if req.url.path == "/api/show":
        return httpx.Response(200, json={})
    await asyncio.sleep(30)


@pytest.mark.parametrize("kw,kind", [({"timeout": 0.05}, "timeout"), ({"cancel_after": 0.05}, "cancelled")])
def test_timeout_and_cancel_return_promptly(kw, kind):
    with pytest.raises(ModelError) as e:
        chat(slow, **kw)
    assert e.value.kind == kind and e.value.wall_ms < 2000


def test_missing_model_offline_and_broken_stream():
    with pytest.raises(ModelError, match="ollama pull m") as e:
        chat(lambda r: httpx.Response(404))
    assert e.value.kind == "missing_model"

    def refuse(req):
        raise httpx.ConnectError("no")

    with pytest.raises(ModelError) as e:
        chat(refuse)
    assert e.value.kind == "unavailable"
    with pytest.raises(ModelError) as e:
        chat(lambda r: httpx.Response(200, json={}) if r.url.path == "/api/show" else httpx.Response(200, text=""))
    assert e.value.kind == "provider"


def test_remote_ollama_needs_an_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://10.0.0.5:11434")
    with pytest.raises(ValueError, match="leave this machine"):
        load_settings()
    monkeypatch.setenv("AGENTROI_ALLOW_REMOTE_OLLAMA", "1")
    assert load_settings().ollama_base_url.endswith("10.0.0.5:11434")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1.evil.com")
    monkeypatch.delenv("AGENTROI_ALLOW_REMOTE_OLLAMA")
    with pytest.raises(ValueError):
        load_settings()
