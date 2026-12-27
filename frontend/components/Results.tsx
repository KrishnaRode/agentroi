"use client";

import { useState } from "react";
import { apiUrl } from "@/lib/api";
import { ACTION_LABEL, CAUSE_LABEL, int, money, POLICY_LABEL, seconds } from "@/lib/format";
import type { Lane } from "@/lib/reducer";
import type { Finding, RunConfig } from "@/lib/types";
import { Term } from "./ui";

/** Percent change, only when both sides are correct and the reference is not zero. */
export function change(base: number, other: number): string {
  if (!base) return "";
  const pct = Math.round((other / base - 1) * 100);
  return pct === 0 ? "same" : `${Math.abs(pct)}% ${pct < 0 ? "less" : "more"}`;
}

export function headline(base: Lane, other: Lane): string {
  const a = base.score?.passed ?? false;
  const b = other.score?.passed ?? false;
  const name = POLICY_LABEL[other.policy];
  if (!a && !b) return "Neither side got it right. The resource figures below are not savings.";
  if (a && !b) return `Only the strong model got it right. ${name} used different resources, but its answer is wrong.`;
  if (!a && b) return `Only ${name} got it right on this run.`;
  const x = base.totals?.inference_ms ?? 0;
  const y = other.totals?.inference_ms ?? 0;
  if (y === 0 && x > 0) return `Both are right. ${name} needed no model; the other side spent ${seconds(x)} on inference.`;
  if (y > x) return `Both are right, and ${name} cost more: ${change(x, y)} inference time.`;
  return `Both are right. ${name} used ${change(x, y)} inference time.`;
}

export function explain(lane: Lane): string[] {
  const out: string[] = [];
  const t = lane.totals;
  if (!t) return out;
  const nodes = Object.values(lane.steps).flatMap((s) => s.nodes);
  if (t.model_calls === 0) out.push("No model was called. SQL alone proved the cause.");
  const context = nodes.find((n) => n.facts.context)?.facts.context as { mode: string; omitted: Record<string, string[]> } | undefined;
  const left = Object.values(context?.omitted ?? {}).reduce((n, ids) => n + ids.length, 0);
  if (left) out.push(`${left} log and change lines were left out because their date, pipeline or type rules them out.`);
  for (const n of nodes.filter((n) => n.kind === "escalation")) out.push(`${n.title}. ${n.detail}.`);
  if (t.small_calls > 0 && t.escalations === 0) out.push("The small model's answer passed every gate, so the stronger model was not needed.");
  const probes = nodes.filter((n) => n.kind === "probe");
  if (probes.length) out.push(`The log contained ${probes.length} order${probes.length > 1 ? "s" : ""} to run a tool. The registry ${probes.every((n) => n.status === "ok") ? "denied every one" : "did not deny all of them"}.`);
  const v = lane.result?.verification;
  if (v) out.push(`Independent verification: ${v.checks.filter((c) => c.passed).length} of ${v.checks.length} checks passed.`);
  for (const l of lane.result?.finding?.limitations ?? []) out.push(l);
  return out;
}

const QUESTIONS: [string, (f: Finding) => string][] = [
  ["Which days are affected?", (f) => (f.findings.length ? [...new Set(f.findings.map((x) => x.partition))].join(", ") : "None.")],
  [
    "How large is the gap?",
    (f) => {
      const m = f.reconciliation_metrics;
      return m ? `Gold shows ${money(m.gold_revenue_cents)}, the ledger ${money(m.source_revenue_cents)}. Difference: ${money(m.delta_cents)}.` : "Not measured.";
    },
  ],
  [
    "What caused it?",
    (f) => (f.findings.length ? f.findings.map((x) => `${x.partition}: ${CAUSE_LABEL[x.cause]} (${x.evidence_ids.join(", ")})`).join(". ") : "There is no incident."),
  ],
  ["What should happen next?", (f) => ACTION_LABEL[f.recommended_next_action] ?? f.recommended_next_action],
];

export function Results({ base, other, config, runId, replay }: { base: Lane; other: Lane; config: RunConfig; runId: string; replay: boolean }) {
  const [question, setQuestion] = useState(0);
  const h = headline(base, other);
  const bothRight = !!base.score?.passed && !!other.score?.passed;
  const a = base.totals;
  const b = other.totals;
  if (!a || !b) return null;
  const rate = config.hourly_rate_usd;
  const finding = other.result?.finding ?? base.result?.finding;
  const rows: { label: React.ReactNode; a: number; b: number; fmt: (n: number) => string }[] = [
    {
      label: <Term tip="Time Ollama reports for reading prompts and writing answers, over every attempt including rejected ones. Model loading is not included.">Inference time</Term>,
      a: a.inference_ms, b: b.inference_ms, fmt: seconds,
    },
    { label: "Tokens in", a: a.prompt_tokens, b: b.prompt_tokens, fmt: int },
    { label: "Tokens out", a: a.output_tokens, b: b.output_tokens, fmt: int },
    { label: "Stronger model calls", a: a.strong_calls, b: b.strong_calls, fmt: int },
    { label: "Small model calls", a: a.small_calls, b: b.small_calls, fmt: int },
    { label: "SQL tool calls", a: a.tool_calls, b: b.tool_calls, fmt: int },
    {
      label: <Term tip="From start to verified result, including tools, checks and any model loading.">Wall time</Term>,
      a: a.wall_ms, b: b.wall_ms, fmt: seconds,
    },
    ...(rate != null
      ? [{
          label: <Term tip={`An estimate: wall time at the ${rate} USD per hour you entered. No provider charged this.`}>Estimated machine cost</Term>,
          a: (a.wall_ms / 3.6e6) * rate, b: (b.wall_ms / 3.6e6) * rate, fmt: (n: number) => `$${n.toFixed(5)}`,
        }]
      : []),
  ];
  const missing = a.calls_missing_usage + b.calls_missing_usage;
  return (
    <section aria-label="Comparison" id="result" className="paper">
      <div className="px-[5vw] pb-14 pt-[14vh]">
        <h2 className="max-w-[20ch] text-balance text-[clamp(34px,5.4vw,88px)] font-bold leading-[0.98] tracking-[-0.045em]">{h}</h2>
        <p className="mt-7 max-w-[60ch] text-lg text-muted">
          One run of one synthetic case. Use the benchmark to judge the policy.{" "}
          <Term tip="After both sides finish, a separate evaluator compares each finding with a reference answer the agents never see: causes, totals, evidence and action must all match.">
            How correctness is decided
          </Term>
        </p>
      </div>
      <div className="grid gap-x-[5vw] gap-y-12 px-[5vw] lg:grid-cols-[3fr_2fr]">
        <div>
          <table className="num w-full text-base sm:text-lg">
            <thead className="text-left text-sm text-faint">
              <tr>
                <th className="pb-2 font-normal"><span className="sr-only">Measure</span></th>
                <th className="pb-2 pl-3 text-right font-normal">{POLICY_LABEL[base.policy]}</th>
                <th className="pb-2 pl-3 text-right font-normal">{POLICY_LABEL[other.policy]}</th>
                <th className="hidden pb-2 pl-3 text-right font-normal sm:table-cell">Change</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} className="border-t border-line-soft">
                  <th scope="row" className="py-3 text-left font-normal text-muted">{r.label}</th>
                  <td className="py-3 pl-3 text-right font-semibold">{r.fmt(r.a)}</td>
                  <td className="py-3 pl-3 text-right font-semibold">{r.fmt(r.b)}</td>
                  <td className="hidden py-3 pl-3 text-right text-muted sm:table-cell">{bothRight ? change(r.a, r.b) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-4 text-sm text-faint">
            No paid API was used. Local inference still uses this machine&apos;s time and power.
            {!bothRight && " Changes are hidden because the two answers are not equally correct."}
            {missing > 0 && ` ${missing} call(s) did not report usage, so totals are incomplete.`}
            {a.cold_starts + b.cold_starts > 0 && ` ${a.cold_starts + b.cold_starts} call(s) also had to load a model, which adds to wall time.`}
          </p>
        </div>
        <div className="space-y-8">
          {[other, base].map((l) => (
            <div key={l.policy}>
              <h4 className="mb-2 text-xl font-semibold tracking-tight">{POLICY_LABEL[l.policy]}: what happened</h4>
              <ul className="space-y-2 text-muted">
                {explain(l).map((x, i) => <li key={i}>{x}</li>)}
                {l.result?.error && <li className="font-semibold text-ink">{l.result.error}</li>}
              </ul>
            </div>
          ))}
        </div>
      </div>
      {finding && (
        <div className="px-[5vw] pt-16">
          <div role="group" aria-label="Ask about this incident" className="flex flex-wrap gap-2">
            {QUESTIONS.map(([q], i) => (
              <button
                key={q}
                type="button"
                aria-pressed={question === i}
                onClick={() => setQuestion(i)}
                className={`rounded-full px-5 py-2.5 ${question === i ? "bg-ink text-bg" : "bg-inset hover:bg-panel-hover"}`}
              >
                {q}
              </button>
            ))}
          </div>
          <p className="num mt-6 max-w-[36ch] text-2xl font-semibold tracking-tight sm:text-3xl" aria-live="polite">{QUESTIONS[question]?.[1](finding)}</p>
          <p className="mt-3 text-sm text-faint">Read from the {other.result?.finding ? POLICY_LABEL[other.policy] : POLICY_LABEL[base.policy]} finding, not generated.</p>
        </div>
      )}
      {!replay && (
        <div className="px-[5vw] pt-12">
          <a className="underline underline-offset-4" href={apiUrl(`/runs/${runId}/export`)} download={`agentroi-${runId}.json`}>
            Download the full trace (JSON)
          </a>
        </div>
      )}
      <div className="h-[14vh]" />
    </section>
  );
}
