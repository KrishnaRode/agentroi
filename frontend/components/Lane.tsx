"use client";

import { useEffect, useState } from "react";
import { ACTION_LABEL, CAUSE_LABEL, int, POLICY_LABEL, seconds } from "@/lib/format";
import { STEP_IDS, type Lane as LaneState, type NodeKind, type Step, type TraceNode } from "@/lib/reducer";
import type { StepId } from "@/lib/types";
import { Button } from "./ui";

export const KIND: Record<NodeKind, string> = {
  code: "Code",
  tool: "SQL tool",
  small: "Small model",
  strong: "Stronger model",
  gate: "Gate",
  escalation: "Escalation",
  probe: "Safety self-test",
  fault: "Test fault",
  blocked: "Blocked",
};

/** A bigger, fuller mark means a more expensive step. */
export function Mark({ kind, failed = false, running = false }: { kind: NodeKind; failed?: boolean; running?: boolean }) {
  const box = {
    code: <rect x="6.5" y="6.5" width="5" height="5" fill="none" stroke="currentColor" />,
    tool: <rect x="6" y="6" width="6" height="6" fill="currentColor" />,
    small: <path d="M4 4h10v10H4zM4 9h10v5H4z" fill="none" stroke="currentColor" strokeWidth="1.5" />,
    strong: <rect x="1" y="1" width="16" height="16" fill="currentColor" />,
    gate: <path d="M3 9.5l4 4 8-9" fill="none" stroke="currentColor" strokeWidth="2" />,
    probe: <path d="M3 9.5l4 4 8-9" fill="none" stroke="currentColor" strokeWidth="2" />,
    escalation: <path d="M9 16V3M3.5 8.5L9 3l5.5 5.5" fill="none" stroke="currentColor" strokeWidth="2" />,
    fault: <path d="M9 2v9M9 14v2" fill="none" stroke="currentColor" strokeWidth="2.5" />,
    blocked: null,
  }[kind];
  return (
    <svg aria-hidden viewBox="0 0 18 18" className={`size-[18px] shrink-0 ${running ? "blink" : ""}`}>
      {failed || !box ? <path d="M3.5 3.5l11 11M14.5 3.5l-11 11" stroke="currentColor" strokeWidth="2.5" /> : box}
      {kind === "small" && !failed && <rect x="4" y="9" width="10" height="5" fill="currentColor" />}
    </svg>
  );
}

const STEP_LABEL: Record<StepId, string> = {
  plan: "Choose evidence",
  collect: "Measure in SQL",
  diagnose: "Explain the gap",
  recommend: "Recommend",
  verify: "Verify independently",
};

/** `now` is real time for a live run and recorded time during playback. */
export function useElapsed(since: string | null, running: boolean, now: () => number) {
  const [at, setAt] = useState(now);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setAt(now()), 100);
    return () => clearInterval(t);
  }, [running, now]);
  return since ? Math.max(0, at - new Date(since).getTime()) : 0;
}

export function verdict(lane: LaneState): { text: string; short: string } {
  if (lane.status === "waiting") return { text: "Waiting for its turn", short: "Up next" };
  if (lane.status === "running") return { text: "Running", short: "Running" };
  if (lane.status === "cancelled") return { text: "Cancelled", short: "Cancelled" };
  if (lane.status === "failed") return { text: "Run failed", short: "Run failed" };
  if (!lane.score) return { text: "Scoring", short: "Scoring" };
  return lane.score.passed
    ? { text: "Correct, matches the reference", short: "Correct answer" }
    : { text: "Wrong, does not match the reference", short: "Wrong answer" };
}

function Node({ node, selected, onSelect }: { node: TraceNode; selected: boolean; onSelect: () => void }) {
  const failed = node.status === "failed";
  const model = node.kind === "small" || node.kind === "strong";
  const inline = node.kind === "tool" && node.status === "ok";
  const reasons = (node.facts.route as { selection_reason_codes?: string[] } | undefined)?.selection_reason_codes;
  return (
    <li className="appear">
      <button
        type="button"
        onClick={onSelect}
        aria-pressed={selected}
        className={`flex w-full items-start gap-3.5 rounded-xl px-3 py-1.5 text-left hover:bg-panel-hover ${selected ? "bg-panel-hover" : ""}`}
      >
        <span className="mt-[3px]">
          <Mark kind={node.kind} failed={failed} running={node.status === "running"} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-baseline gap-x-2">
            <span className={model || failed || node.kind === "escalation" ? "font-semibold" : ""}>
              {KIND[node.kind]}
              {node.status === "running" && <span className="sr-only"> running</span>}
              {failed && <span className="sr-only"> failed</span>}
            </span>
            <span className="truncate text-muted">{node.title}</span>
            {inline && <span className="num text-sm text-faint">{node.detail}</span>}
          </span>
          {node.detail && !inline && <span className="num block text-sm leading-relaxed text-muted">{node.detail}</span>}
          {reasons && node.kind !== "code" && <span className="block font-mono text-xs text-faint">{reasons.join(" ")}</span>}
        </span>
      </button>
    </li>
  );
}

function StepRow({
  id,
  step,
  selected,
  onSelect,
}: {
  id: StepId;
  step: Step;
  selected: string | null;
  onSelect: (n: TraceNode) => void;
}) {
  return (
    <div className="border-t border-line-soft px-[calc(5vw-12px)] py-5">
      <div className="mb-2 flex items-baseline justify-between px-3">
        <h4 className={`text-xl font-semibold tracking-tight ${step.status === "pending" ? "text-faint" : ""}`}>{STEP_LABEL[id]}</h4>
        <span className="num text-sm text-faint">
          {step.elapsedMs != null ? seconds(step.elapsedMs, step.elapsedMs < 1000 ? 2 : 1) : step.status === "stopped" ? "stopped" : ""}
        </span>
      </div>
      <ol>
        {step.nodes.map((n) => (
          <Node key={n.id} node={n} selected={selected === n.id} onSelect={() => onSelect(n)} />
        ))}
      </ol>
    </div>
  );
}

export function Lane({
  lane,
  selected,
  onSelect,
  onRetry,
  now,
  paper = false,
}: {
  lane: LaneState;
  selected: string | null;
  onSelect: (n: TraceNode) => void;
  onRetry?: () => void;
  now: () => number;
  paper?: boolean;
}) {
  const running = lane.status === "running";
  const elapsed = useElapsed(lane.startedAt, running, now);
  const v = verdict(lane);
  const t = lane.totals;
  const f = lane.result?.finding;
  return (
    <section aria-label={POLICY_LABEL[lane.policy]} className={`lane ${paper ? "paper" : "bg-black"}`}>
      <header className="px-[5vw] pb-6 pt-14">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4">
          <h3 className="text-3xl font-bold tracking-[-0.03em] sm:text-4xl">{POLICY_LABEL[lane.policy]}</h3>
          <span aria-live="polite">
            {v.text}
          </span>
        </div>
        <dl className="num mt-6 grid grid-cols-3 gap-x-4 gap-y-4 xl:grid-cols-6">
          {(
            [
              ["Model calls", t ? int(t.model_calls) : "0"],
              ["Tokens in", t ? int(t.prompt_tokens) : "0"],
              ["Tokens out", t ? int(t.output_tokens) : "0"],
              ["Wall time", seconds(running ? elapsed : (t?.wall_ms ?? 0))],
              ["Rejected", t ? int(t.validation_failures) : "0"],
              ["Escalated", t ? int(t.escalations) : "0"],
            ] as const
          ).map(([label, value]) => (
            <div key={label}>
              <dt className="text-sm text-faint">{label}</dt>
              <dd className="text-lg font-semibold">{value}</dd>
            </div>
          ))}
        </dl>
      </header>
      {STEP_IDS.map((id) => (
        <StepRow key={id} id={id} step={lane.steps[id]} selected={selected} onSelect={onSelect} />
      ))}
      <footer className="border-t border-line-soft px-[5vw] pb-14 pt-7">
        {f ? (
          <>
            <ul className="space-y-1 text-xl font-semibold tracking-tight">
              {f.findings.length === 0 && <li>{CAUSE_LABEL.no_incident}</li>}
              {f.findings.map((x) => (
                <li key={x.discrepancy_id} className="flex flex-wrap gap-x-3">
                  <span className="num text-muted">{x.partition}</span>
                  <span>{CAUSE_LABEL[x.cause]}</span>
                  <span className="font-mono text-xs font-normal leading-7 text-faint">{x.evidence_ids.join(" ")}</span>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-muted">{ACTION_LABEL[f.recommended_next_action] ?? f.recommended_next_action}</p>
            {lane.score && !lane.score.passed && <p className="mt-3 font-semibold">{lane.score.detail.join(". ")}</p>}
          </>
        ) : lane.result?.error ? (
          <p className="font-semibold">{lane.result.error}</p>
        ) : (
          <p className="text-faint">The finding appears here.</p>
        )}
        {onRetry && (lane.status === "failed" || lane.status === "cancelled" || lane.status === "completed") && (
          <Button tone="quiet" className="mt-4" onClick={onRetry}>
            Run this side again
          </Button>
        )}
      </footer>
    </section>
  );
}
