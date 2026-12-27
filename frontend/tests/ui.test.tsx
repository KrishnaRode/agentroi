import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReportView } from "@/components/Benchmark";
import { blockUnit } from "@/components/Race";
import { change, headline } from "@/components/Results";
import { Workbench } from "@/components/Workbench";
import { newLane, type Lane } from "@/lib/reducer";
import type { BenchmarkReport, Policy, Totals } from "@/lib/types";
import { totals } from "./data";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const lane = (policy: Policy, passed: boolean, inference_ms: number): Lane => ({
  ...newLane(policy),
  status: "completed",
  totals: { ...(totals as Totals), inference_ms },
  score: { passed, components: {}, critical_violation: false, detail: [] },
});

describe("headline", () => {
  it("never calls a cheaper wrong answer a saving", () => {
    expect(headline(lane("baseline", true, 9000), lane("optimized", false, 1000))).toContain("answer is wrong");
    expect(headline(lane("baseline", false, 9000), lane("optimized", false, 1000))).toContain("not savings");
  });
  it("says so when the optimizer costs more", () => {
    expect(headline(lane("baseline", true, 1000), lane("optimized", true, 1500))).toContain("cost more: 50% more");
  });
  it("reports a real reduction and a run with no model", () => {
    expect(headline(lane("baseline", true, 2000), lane("optimized", true, 1000))).toContain("50% less");
    expect(headline(lane("baseline", true, 2000), lane("optimized", true, 0))).toContain("needed no model");
  });
  it("gives no percentage for a zero reference", () => expect(change(0, 5)).toBe(""));
});

it("draws both piles on one scale that grows only when needed", () => {
  expect(blockUnit(2900, 400)).toBe(10);
  expect(blockUnit(9000, 400)).toBe(50);
  expect(blockUnit(900000, 100)).toBe(9000);
});

const summary = {
  attempted: 32, passed: 0, pass_rate_ci95: [0, 0.1], failed_runs: 32, critical_violations: 0, correct_abstentions: 0,
  wrong_but_passed_runtime_checks: 0, wrong_and_left_open: 0, model_calls: 0, small_calls: 0, strong_calls: 0, escalations: 0, prompt_tokens: 0,
  output_tokens: 0, cases_without_model_calls: 0, inference_s: 5, inference_s_per_success: null, tokens_per_success: null,
  wall_p50_s: null, wall_p95_s: null, estimated_cost_per_success_usd: null,
};

it("shows N/A, not zero, when nothing passed, and keeps the warnings visible", () => {
  const report = {
    manifest: { created_at: "2026-01-01T00:00:00Z", split: "holdout", case_ids: ["H01"], repetitions: 1, policies: ["baseline"],
      config: { small_model: "s", strong_model: "b" } },
    warnings: ["Small sample"], policies: { baseline: summary }, versus_baseline: {}, cases: [],
  } as unknown as BenchmarkReport;
  render(<ReportView report={report} id="x" />);
  expect(screen.getAllByText("N/A").length).toBeGreaterThanOrEqual(3);
  expect(screen.getByText("Small sample")).toBeTruthy();
});

const defaults = {
  small_model: "qwen3:4b-instruct", strong_model: "qwen3:8b", quality_threshold: 0.7, max_model_calls: 6, deadline_s: 240,
  token_budget: 40000, call_timeout_s: 120, num_ctx: 8192, local_only: true, hourly_rate_usd: null, fault: "none",
};
function serve(models: object) {
  const routes: Record<string, unknown> = {
    "/scenarios": { scenarios: [{ id: "ambiguous", label: "Ambiguous", difficulty: "ambiguous", title: "Title", summary: "S" }], tools: [] },
    "/models": { version: "1", detail: "", models: [], defaults, calibration: { available: false, matches_defaults: false, artifact: null }, ...models },
    "/runs": [], "/replays": [], "/benchmarks": [],
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(routes[url.split("/api")[1]!]))));
  HTMLDialogElement.prototype.showModal ??= () => {};
  HTMLDialogElement.prototype.close ??= () => {};
}

describe("Workbench states", () => {
  it("explains a stopped Ollama and disables the run", async () => {
    serve({ reachable: false });
    render(<Workbench />);
    expect(await screen.findByText("ollama serve")).toBeTruthy();
    expect((screen.getByText("Race them") as HTMLButtonElement).disabled).toBe(true);
  });
  it("gives the exact command for a missing model", async () => {
    serve({ reachable: true, models: [{ name: "qwen3:8b" }] });
    render(<Workbench />);
    expect(await screen.findByText("ollama pull qwen3:4b-instruct")).toBeTruthy();
  });
  it("shows a rejected start as an error and stays usable", async () => {
    serve({ reachable: true, models: [{ name: "qwen3:8b" }, { name: "qwen3:4b-instruct" }] });
    render(<Workbench />);
    const button = await screen.findByText("Race them");
    const old = fetch;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? new Response(JSON.stringify({ error: { code: "busy", message: "Another run is in progress." } }), { status: 409 })
        : old(url)));
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toContain("Another run is in progress.");
    expect((screen.getByText("Race them") as HTMLButtonElement).disabled).toBe(false);
  });
  it("connects by itself when the backend starts after the page", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("no"))));
    render(<Workbench />);
    await screen.findAllByText(/backend is not running/);
    serve({ reachable: true, models: [{ name: "qwen3:8b" }, { name: "qwen3:4b-instruct" }] });
    expect(await screen.findByText("Race them", {}, { timeout: 4500 })).toBeTruthy();
    expect(screen.queryByText(/backend is not running/)).toBeNull();
  });
  it("explains a stopped backend", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("no"))));
    render(<Workbench />);
    expect((await screen.findAllByText(/backend is not running/)).length).toBeGreaterThan(0);
  });
});
