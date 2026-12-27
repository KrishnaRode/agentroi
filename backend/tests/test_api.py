import asyncio
import json
import time

import pytest
from conftest import CONFIG, FULL_PLAN, FakeModel, correct_readings
from fastapi.testclient import TestClient

from agentroi.api import create_app
from agentroi.fixtures.suites import SCENARIO_BY_ID
from agentroi.providers.base import Health, ModelInfo
from agentroi.settings import Settings
from agentroi.telemetry.events import Event
from agentroi.telemetry.store import EventStore


class SmartModel(FakeModel):
    """Answers by schema, so the order in which policies run does not matter."""

    def __init__(self, scenario="ambiguous"):
        super().__init__([])
        self.answer, _ = correct_readings(SCENARIO_BY_ID[scenario].spec)
        self.block = False

    async def health(self):
        return Health(
            reachable=True,
            version="t",
            models=[ModelInfo(name=CONFIG.small_model), ModelInfo(name=CONFIG.strong_model)],
        )

    async def chat(self, **kw):
        if self.block:
            await kw["cancel"].wait()
            from agentroi.providers.base import ModelError

            self.replies = [ModelError("cancelled", "stop")]
        else:
            self.replies = [FULL_PLAN if "tool_calls" in json.dumps(kw["schema"]) else self.answer]
        return await super().chat(**kw)


def make(tmp_path, model):
    s = Settings("http://127.0.0.1:1", CONFIG.small_model, CONFIG.strong_model, tmp_path / "d", tmp_path / "b", None,
                 ("http://localhost:3000",))  # fmt: skip
    return TestClient(create_app(s, model))


def wait(client, url, status=("completed", "failed", "cancelled")):
    for _ in range(200):
        body = client.get(url).json()
        if body["status"] in status:
            return body
        time.sleep(0.05)
    raise AssertionError("timed out")


def read_events(client, run_id, **kw):
    text = client.get(f"/api/runs/{run_id}/events", **kw).text
    assert text.rstrip().endswith("event: end\ndata: {}")
    return [json.loads(x[6:]) for x in text.splitlines() if x.startswith("data: {") and x != "data: {}"]


def test_comparison_end_to_end_reconnect_export_and_retry(tmp_path):
    with make(tmp_path, SmartModel()) as c:
        r = c.post("/api/runs", json={"scenario_id": "ambiguous"})
        assert r.status_code == 201
        run_id = r.json()["id"]
        assert wait(c, f"/api/runs/{run_id}")["status"] == "completed"
        events = read_events(c, run_id)
        seqs = [e["seq"] for e in events]
        assert seqs == list(range(1, len(seqs) + 1))
        scores = {e["policy"]: e["payload"]["score"]["passed"] for e in events if e["type"] == "evaluated"}
        assert scores == {"baseline": True, "optimized": True}
        # Reconnecting resumes after the last event the browser saw.
        rest = read_events(c, run_id, headers={"Last-Event-ID": str(seqs[-3])})
        assert [e["seq"] for e in rest] == seqs[-2:]
        assert c.get(f"/api/runs/{run_id}/export").json()["events"] == events

        c.post(f"/api/runs/{run_id}/retry", json={"policy": "optimized"})
        wait(c, f"/api/runs/{run_id}")
        again = read_events(c, run_id, headers={"Last-Event-ID": str(seqs[-1])})
        assert {e["policy"] for e in again} == {None, "optimized"}
        assert again[0]["seq"] == seqs[-1] + 1


def test_cancel_and_busy(tmp_path):
    model = SmartModel()
    model.block = True
    with make(tmp_path, model) as c:
        run_id = c.post("/api/runs", json={"scenario_id": "ambiguous"}).json()["id"]
        assert c.post("/api/runs", json={"scenario_id": "easy"}).json()["error"]["code"] == "busy"
        c.post(f"/api/runs/{run_id}/cancel")
        assert wait(c, f"/api/runs/{run_id}")["status"] == "cancelled"
        assert c.post(f"/api/runs/{run_id}/cancel").status_code == 409


def test_benchmark_report_formats_and_warnings(tmp_path):
    with make(tmp_path, SmartModel()) as c:
        b = c.post("/api/benchmarks", json={"limit": 3, "policies": ["baseline", "optimized"]}).json()
        assert wait(c, f"/api/benchmarks/{b['id']}")["status"] == "completed"
        rep = c.get(f"/api/benchmarks/{b['id']}/report").json()
        assert all(p["attempted"] == 3 for p in rep["policies"].values())
        assert any("PRELIMINARY" in w for w in rep["warnings"])
        assert c.get(f"/api/benchmarks/{b['id']}/report?format=csv").text.count("\n") == 7
        assert "Every failed case" in c.get(f"/api/benchmarks/{b['id']}/report?format=md").text


@pytest.mark.parametrize(
    "body,status,code",
    [
        ({"scenario_id": "nope"}, 404, "unknown_scenario"),
        ({"scenario_id": "easy", "config": {"small_model": "x; rm -rf /"}}, 422, "invalid_request"),
        ({"scenario_id": "easy", "config": {"small_model": "other:1b"}}, 409, "missing_model"),
        ({"scenario_id": "easy", "config": {"local_only": False}}, 422, "invalid_request"),
        ({"scenario_id": "easy", "config": {"ollama_base_url": "http://evil"}}, 422, "invalid_request"),
        ({"scenario_id": "easy", "policies": ["optimized", "calibrated"]}, 409, "not_calibrated"),
    ],
)
def test_bad_requests_get_a_consistent_error(tmp_path, body, status, code):
    with make(tmp_path, SmartModel()) as c:
        r = c.post("/api/runs", json=body)
        assert (r.status_code, r.json()["error"]["code"]) == (status, code)


def test_foreign_origins_hosts_and_paths_are_refused(tmp_path):
    with make(tmp_path, SmartModel()) as c:
        r = c.post("/api/runs", json={"scenario_id": "easy"}, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403
        assert c.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
        assert c.get("/api/replays/..%2F..%2Fsecret").status_code == 404
        assert c.get("/api/runs/run_missing/events").status_code == 404


def test_offline_ollama_is_explained(tmp_path):
    from agentroi.providers.ollama import OllamaAdapter

    with make(tmp_path, OllamaAdapter("http://127.0.0.1:1")) as c:
        assert c.get("/api/models").json()["reachable"] is False
        r = c.post("/api/runs", json={"scenario_id": "easy"})
        assert r.status_code == 503 and "ollama serve" in r.json()["error"]["message"]


def test_store_rejects_a_duplicate_event_and_flags_interrupted_runs():
    s = EventStore(":memory:")
    e = Event(run_id="r", seq=1, type="run_started")
    s.append(e)
    with pytest.raises(Exception, match="UNIQUE"):
        s.append(e)
    s.save_run("r", "run", "t", "running", {"id": "r"})
    s.mark_interrupted()
    assert s.get_run("r")["status"] == "interrupted"
    assert asyncio  # imported for the adapter's event type
