import { describe, expect, it } from "vitest";
import { applyEvent, newRun, type RunState } from "@/lib/reducer";
import type { Policy, RunEvent, StepId } from "@/lib/types";
import { totals } from "./data";

let seq = 0;
const ev = (type: string, payload: object = {}, step: StepId | null = null, policy: Policy | null = "optimized"): RunEvent => ({
  run_id: "r", seq: ++seq, type, policy, step_id: step, ts: "2026-01-01T00:00:00Z", payload,
});
const play = (state: RunState, events: RunEvent[]) => events.reduce(applyEvent, state);
const usage = { prompt_tokens: 100, output_tokens: 20, wall_ms: 1200 };

const story = () => {
  seq = 0;
  return [
    ev("run_started", {}, null, null),
    ev("run_started"),
    ev("step_started", {}, "diagnose"),
    ev("context_prepared", { mode: "compact" }, "diagnose"),
    ev("route_selected", { decision: { strategy: "small", selection_reason_codes: ["SMALL_MODEL_ELIGIBLE"] }, why: "w" }, "diagnose"),
    ev("model_started", { tier: "small", model: "m", attempt: 1, totals }, "diagnose"),
    ev("model_completed", { tier: "small", usage, output: {}, totals }, "diagnose"),
  ];
};

describe("applyEvent", () => {
  it("builds nodes from events and attaches route and context to the model call", () => {
    const step = play(newRun(["baseline", "optimized"]), story()).lanes.optimized!.steps.diagnose;
    expect(step.nodes).toHaveLength(1);
    expect(step.nodes[0]).toMatchObject({ kind: "small", status: "ok", detail: "100 in, 20 out, 1.2 s" });
    expect(step.nodes[0]!.facts).toMatchObject({ context: { mode: "compact" }, route: { strategy: "small" } });
  });

  it("counts streamed output only until the real token count arrives", () => {
    const events = story();
    const writing = { ...events.at(-1)!, type: "model_progress", payload: { tier: "small", chunks: 40 } } as RunEvent;
    const during = play(newRun(["optimized"]), [...events.slice(0, -1), writing]);
    expect(during.lanes.optimized!.writing).toBe(40);
    expect(applyEvent(during, { ...events.at(-1)!, seq: writing.seq + 1 }).lanes.optimized!.writing).toBe(0);
  });

  it("ignores events it has already seen", () => {
    const events = story();
    const once = play(newRun(["optimized"]), events);
    expect(play(once, events)).toEqual(once);
  });

  it("does not invent token counts the provider left out", () => {
    const events = story();
    events.at(-1)!.payload.usage = { prompt_tokens: null, output_tokens: null, wall_ms: 1000 };
    expect(play(newRun(["optimized"]), events).lanes.optimized!.steps.diagnose.nodes[0]!.detail).toBe("? in, ? out, 1.0 s");
  });

  it("keeps one side's result when the other fails, and stops its spinner", () => {
    const events = story().slice(0, -1);
    let s = play(newRun(["baseline", "optimized"]), [
      ...events,
      ev("run_failed", { result: { totals, status: "failed", error: "Ollama stopped" } }),
      ev("run_started", {}, null, "baseline"),
      ev("run_completed", { result: { totals, status: "completed" } }, null, "baseline"),
    ]);
    expect(s.lanes.optimized!.status).toBe("failed");
    expect(s.lanes.optimized!.steps.diagnose.nodes[0]!.status).toBe("failed");
    expect(s.lanes.baseline!.status).toBe("completed");
    // A retry resets only the lane that is run again.
    s = applyEvent(s, ev("run_started"));
    expect(s.lanes.optimized!.status).toBe("running");
    expect(s.lanes.optimized!.steps.diagnose.nodes).toHaveLength(0);
    expect(s.lanes.baseline!.status).toBe("completed");
  });

  it("marks cancelled runs", () => {
    const s = play(newRun(["optimized"]), [
      ...story(),
      ev("run_cancelled", { result: { totals, status: "cancelled" } }),
      ev("run_cancelled", {}, null, null),
    ]);
    expect(s.lanes.optimized!.status).toBe("cancelled");
    expect(s.finished).toBe(true);
  });
});
