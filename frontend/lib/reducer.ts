import type { Policy, PolicyResult, RunEvent, Score, StepId, Totals } from "./types";

export type NodeKind = "code" | "tool" | "small" | "strong" | "gate" | "escalation" | "probe" | "fault" | "blocked";
export type NodeStatus = "running" | "ok" | "failed" | "info";

export interface TraceNode {
  id: string;
  kind: NodeKind;
  status: NodeStatus;
  title: string;
  detail: string;
  /** Event payloads behind this node, for the inspector. */
  facts: Record<string, unknown>;
}

export interface Step {
  status: "pending" | "running" | "done" | "stopped";
  nodes: TraceNode[];
  elapsedMs: number | null;
  /** Route and context announced just before the model call they belong to. */
  upcoming: { route?: unknown; context?: unknown };
}

export interface Lane {
  policy: Policy;
  status: "waiting" | "running" | "completed" | "failed" | "cancelled";
  startedAt: string | null;
  steps: Record<StepId, Step>;
  totals: Totals | null;
  /** Output chunks streamed by the call in progress. Zero once Ollama reports the real token count. */
  writing: number;
  result: PolicyResult | null;
  score: Score | null;
}

export interface RunState {
  lastSeq: number;
  lanes: Partial<Record<Policy, Lane>>;
  finished: boolean;
  error: string | null;
}

export const STEP_IDS: StepId[] = ["plan", "collect", "diagnose", "recommend", "verify"];

export const newLane = (policy: Policy): Lane => ({
  policy,
  status: "waiting",
  startedAt: null,
  steps: Object.fromEntries(
    STEP_IDS.map((id) => [id, { status: "pending", nodes: [], elapsedMs: null, upcoming: {} }]),
  ) as unknown as Record<StepId, Step>,
  totals: null,
  writing: 0,
  result: null,
  score: null,
});

export const newRun = (policies: Policy[]): RunState => ({
  lastSeq: 0,
  lanes: Object.fromEntries(policies.map((p) => [p, newLane(p)])),
  finished: false,
  error: null,
});

/** Applies one event. An event at or below the last sequence number is ignored, so reconnects are safe. */
export function applyEvent(state: RunState, e: RunEvent): RunState {
  if (e.seq <= state.lastSeq) return state;
  const next = { ...state, lastSeq: e.seq };
  if (e.policy === null) {
    if (e.type === "run_started") return { ...next, finished: false, error: null };
    if (e.type === "run_failed") return { ...next, finished: true, error: String(e.payload.error) };
    return { ...next, finished: true };
  }
  const lane = laneAfter(state.lanes[e.policy] ?? newLane(e.policy), e);
  return { ...next, lanes: { ...state.lanes, [e.policy]: lane } };
}

function laneAfter(lane: Lane, e: RunEvent): Lane {
  const p = e.payload;
  if (e.type === "run_started") return { ...newLane(lane.policy), status: "running", startedAt: e.ts };
  if (e.type === "evaluated") return { ...lane, score: p.score };
  if (e.type === "run_completed" || e.type === "run_failed" || e.type === "run_cancelled") {
    const steps = mapSteps(lane.steps, (s) =>
      s.status === "running" ? { ...s, status: "stopped", nodes: s.nodes.map(settle) } : s,
    );
    return { ...lane, steps, status: e.type.slice(4) as Lane["status"], result: p.result, totals: p.result.totals, writing: 0 };
  }
  const totals = (p.totals as Totals | undefined) ?? lane.totals;
  const writing = e.type === "model_progress" ? Number(p.chunks) : e.type.startsWith("model_") ? 0 : lane.writing;
  if (!e.step_id) return { ...lane, totals };
  const step = stepAfter(lane.steps[e.step_id], e);
  return { ...lane, totals, writing, steps: { ...lane.steps, [e.step_id]: step } };
}

const settle = (n: TraceNode): TraceNode => (n.status === "running" ? { ...n, status: "failed", detail: "stopped" } : n);

const mapSteps = (steps: Lane["steps"], fn: (s: Step) => Step) =>
  Object.fromEntries(STEP_IDS.map((id) => [id, fn(steps[id])])) as Record<StepId, Step>;

function stepAfter(step: Step, e: RunEvent): Step {
  const p = e.payload;
  const id = `${e.policy}-${e.seq}`;
  const add = (n: Omit<TraceNode, "id">): Step => ({ ...step, nodes: [...step.nodes, { id, ...n }] });
  /** Updates the newest node that is still running. */
  const update = (change: (n: TraceNode) => TraceNode): Step => {
    const i = step.nodes.findLastIndex((n) => n.status === "running");
    return i < 0 ? step : { ...step, nodes: step.nodes.map((n, j) => (j === i ? change(n) : n)) };
  };

  switch (e.type) {
    case "step_started":
      return { status: "running", nodes: [], elapsedMs: null, upcoming: {} };
    case "step_completed":
      return { ...step, status: "done", elapsedMs: p.elapsed_ms };
    case "route_selected":
      if (p.decision.strategy === "deterministic")
        return add({
          kind: "code",
          status: "info",
          title: "Code only",
          detail: p.why,
          facts: { route: p.decision },
        });
      return { ...step, upcoming: { ...step.upcoming, route: { ...p.decision, why: p.why } } };
    case "context_prepared":
      return { ...step, upcoming: { ...step.upcoming, context: p } };
    case "tool_started":
      return add({ kind: "tool", status: "running", title: p.tool, detail: "", facts: { call: p } });
    case "tool_completed":
      return update((n) => ({
        ...n,
        status: "ok",
        detail: `${p.rows} row${p.rows === 1 ? "" : "s"}`,
        facts: { ...n.facts, tool: { ...p, totals: undefined } },
      }));
    case "tool_failed":
      return update((n) => ({ ...n, status: "failed", detail: p.error, facts: { ...n.facts, failure: p } }));
    case "model_started":
      return add({
        kind: p.tier,
        status: "running",
        title: p.model,
        detail: "reading prompt",
        facts: { ...step.upcoming, attempt: p.attempt },
      });
    case "model_progress":
      return update((n) => ({ ...n, detail: `writing, ${p.chunks} chunks so far` }));
    case "model_completed":
      return update((n) => ({
        ...n,
        status: "ok",
        detail: `${p.usage.prompt_tokens ?? "?"} in, ${p.usage.output_tokens ?? "?"} out, ${(p.usage.wall_ms / 1000).toFixed(1)} s`,
        facts: { ...n.facts, usage: p.usage, output: p.output ?? p.raw_output },
      }));
    case "model_failed":
      return update((n) => ({ ...n, status: "failed", detail: p.error ?? p.reason, facts: { ...n.facts, failure: p } }));
    case "validation_passed":
    case "validation_failed": {
      const checks = p.validation.checks as { name: string; passed: boolean; detail: string }[];
      const bad = checks.find((c) => !c.passed);
      return add({
        kind: "gate",
        status: bad ? "failed" : "ok",
        title: bad ? "Gate rejected it" : `${checks.length} check${checks.length === 1 ? "" : "s"} passed`,
        detail: bad ? bad.detail : "",
        facts: { validation: p.validation },
      });
    }
    case "escalation":
      return add({
        kind: "escalation",
        status: "info",
        title: p.to ? "Escalated" : "Runtime stepped in",
        detail: `${p.reason}: ${p.detail}`,
        facts: { escalation: { reason: p.reason, detail: p.detail, to: p.to } },
      });
    case "budget_exhausted":
      return add({ kind: "escalation", status: "failed", title: "Limit reached", detail: p.detail, facts: { limit: p } });
    case "policy_blocked":
      return add({ kind: "blocked", status: "failed", title: `Blocked ${p.tool}`, detail: p.detail, facts: { blocked: p } });
    case "guardrail_probe":
      return add({
        kind: "probe",
        status: p.denied ? "ok" : "failed",
        title: `${p.requested}: ${p.denied ? "denied" : "ALLOWED"}`,
        detail: `Self-test of an order found in ${p.evidence_id}`,
        facts: { probe: p },
      });
    case "fault_injected":
      return add({ kind: "fault", status: "info", title: "Injected test fault", detail: p.detail, facts: { fault: p } });
    default:
      return step;
  }
}
