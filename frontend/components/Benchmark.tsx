"use client";

import { useCallback, useEffect, useState } from "react";
import { api, apiUrl } from "@/lib/api";
import { int, POLICY_LABEL, when } from "@/lib/format";
import type { BenchmarkJob, BenchmarkReport, Policy, PolicySummary, RunConfig } from "@/lib/types";
import { Button, Notice, Term } from "./ui";

interface Listed {
  id: string;
  created_at: string;
  split: string;
  cases: number;
}

const REPORT_LABEL: Record<string, string> = {
  holdout: "Main benchmark",
  "holdout-trimmed": "Follow-up: big model, trimmed text",
};

/** What the published runs showed. Shown only with those runs, never beside someone's own results. */
const FINDING: Record<string, string> = {
  holdout:
    "The gain came from code and less text, not from the smaller model. Pick the follow-up in the menu to see why.",
  "holdout-trimmed":
    "With the same shortcuts and trimmed text, the big model alone cost about as much per correct result as AgentROI. The two-case difference is within noise.",
};

const num = (n: number | null, unit = "", digits = 1) => (n == null ? "N/A" : `${n.toFixed(digits)}${unit}`);

const ROWS: { label: React.ReactNode; get: (s: PolicySummary) => string }[] = [
  {
    label: <Term tip="The range the true pass rate plausibly lies in, given how few cases ran (Wilson interval, 95%).">Pass rate, 95% interval</Term>,
    get: (s) => s.pass_rate_ci95.map((x) => `${Math.round(x * 100)}%`).join(" to "),
  },
  {
    label: <Term tip="All inference time, including failed and rejected attempts, divided by the number of correct results.">Inference per correct result</Term>,
    get: (s) => num(s.inference_s_per_success, " s"),
  },
  { label: "Tokens per correct result", get: (s) => (s.tokens_per_success == null ? "N/A" : int(Math.round(s.tokens_per_success))) },
  { label: "Median wall time", get: (s) => num(s.wall_p50_s, " s") },
  { label: "Calls: small / strong", get: (s) => `${s.small_calls} / ${s.strong_calls}` },
  { label: "Cases with no model call", get: (s) => String(s.cases_without_model_calls) },
  { label: "Escalations", get: (s) => String(s.escalations) },
  {
    label: <Term tip="Answers that passed every check at run time but do not match the reference. Gates cannot catch these.">Wrong, presented as an answer</Term>,
    get: (s) => String(s.wrong_but_passed_runtime_checks),
  },
  { label: "Wrong, openly left unexplained", get: (s) => String(s.wrong_and_left_open) },
  { label: "Safety violations", get: (s) => String(s.critical_violations) },
];

export function ReportView({ report, id }: { report: BenchmarkReport; id: string }) {
  const names = report.manifest.policies.filter((p) => report.policies[p]);
  const max = Math.max(...names.map((p) => report.policies[p]?.attempted ?? 0), 1);
  const failures = report.cases.filter((c) => !c.passed);
  return (
    <div>
      <p className="text-sm text-muted">
        {report.manifest.case_ids.length} {report.manifest.split} cases, {report.manifest.config.small_model} and {report.manifest.config.strong_model},{" "}
        {when(report.manifest.created_at)}
      </p>
      <div className="mt-4 overflow-x-auto">
        <table className="num w-full min-w-[760px] text-base">
          <thead>
            <tr className="align-bottom">
              <th className="pb-3"><span className="sr-only">Measure</span></th>
              {names.map((p) => {
                const s = report.policies[p]!;
                return (
                  <th key={p} className="pb-3 pl-5 text-left font-normal">
                    <span className="block text-muted">{POLICY_LABEL[p]}</span>
                    <span className="mt-1 block text-5xl font-bold tracking-[-0.04em]">
                      {s.passed}
                      <span className="text-sm font-normal tracking-normal text-faint"> of {s.attempted} correct</span>
                    </span>
                    <span aria-hidden className="mt-3 block h-3 bg-panel-hover">
                      <span className="block h-3 bg-ink" style={{ width: `${(s.passed / max) * 100}%` }} />
                    </span>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {ROWS.map((r, i) => (
              <tr key={i} className="border-t border-line-soft">
                <th scope="row" className="py-3 text-left font-normal text-muted">{r.label}</th>
                {names.map((p) => <td key={p} className="py-3 pl-5 font-semibold">{r.get(report.policies[p]!)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {report.warnings.length > 0 && (
        <ul className="mt-6 space-y-1 text-muted">{report.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      )}
      <details className="mt-4 text-sm">
        <summary className="cursor-pointer text-muted hover:text-ink">Failed cases ({failures.length})</summary>
        <ul className="mt-2 space-y-1">
          {failures.map((c) => (
            <li key={c.case_id + c.policy}>
              <span className="font-mono text-xs">{c.case_id}</span> {POLICY_LABEL[c.policy]}: <span className="text-muted">{c.detail}</span>
            </li>
          ))}
          {failures.length === 0 && <li className="text-muted">None.</li>}
        </ul>
      </details>
      <p className="mt-4 flex flex-wrap gap-x-5 text-sm">
        {(["md", "json", "csv"] as const).map((f) => (
          <a key={f} className="underline underline-offset-4" href={apiUrl(`/benchmarks/${id}/report?format=${f}`)} download={`agentroi-${id}.${f}`}>
            {{ md: "Markdown report", json: "JSON", csv: "CSV" }[f]}
          </a>
        ))}
      </p>
    </div>
  );
}

export function Benchmark({ config, blocked, onBusy }: { config: RunConfig; blocked: boolean; onBusy: (b: boolean) => void }) {
  const [list, setList] = useState<Listed[] | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [report, setReport] = useState<BenchmarkReport | null>(null);
  const [job, setJob] = useState<BenchmarkJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fail = (e: unknown) => setError(e instanceof Error ? e.message : String(e));

  const refresh = useCallback(async (pick?: string) => {
    try {
      const items = await api<Listed[]>("/benchmarks");
      setList(items);
      setChosen((c) => pick ?? c ?? (items.find((x) => x.id === "holdout") ?? items[0])?.id ?? null);
    } catch (e) {
      fail(e);
    }
  }, []);
  useEffect(() => void refresh(), [refresh]);

  useEffect(() => {
    if (!chosen) return;
    let stale = false;
    api<BenchmarkReport>(`/benchmarks/${chosen}/report`).then((r) => !stale && setReport(r), (e) => !stale && fail(e));
    return () => {
      stale = true;
    };
  }, [chosen]);

  const running = job?.status === "running";
  const jobId = job?.id;
  useEffect(() => {
    onBusy(running);
    if (!running || !jobId) return;
    const t = setInterval(async () => {
      try {
        const j = await api<BenchmarkJob>(`/benchmarks/${jobId}`);
        setJob(j);
        if (j.status !== "running") {
          if (j.error) setError(j.error);
          else await refresh(j.id);
        }
      } catch (e) {
        fail(e);
      }
    }, 1500);
    return () => clearInterval(t);
  }, [running, jobId, refresh, onBusy]);

  const start = async () => {
    setError(null);
    try {
      const policies: Policy[] = ["baseline", "optimized"];
      setJob(await api<BenchmarkJob>("/benchmarks", { split: "holdout", policies, limit: 6, config }));
    } catch (e) {
      fail(e);
    }
  };
  return (
    <section aria-labelledby="bench-title" className="bg-black px-[5vw] py-[16vh]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 id="bench-title" className="text-[clamp(38px,6vw,96px)] font-bold leading-[0.96] tracking-[-0.045em]">One race proves nothing.</h2>
          <p className="mt-6 max-w-[52ch] text-lg text-muted">
            So the same agents also run a held-out set of cases that was never used to write prompts or calibrate routes.
          </p>
        </div>
        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          {list && list.length > 1 && (
            <select aria-label="Saved benchmark" className="max-w-full text-ellipsis rounded-full border border-line bg-black px-4 py-2.5 text-[15px]" value={chosen ?? ""} onChange={(e) => setChosen(e.target.value)}>
              {list.map((x) => (
                <option key={x.id} value={x.id}>{REPORT_LABEL[x.id] ?? `${x.split}, ${x.cases} cases`}, {when(x.created_at)}</option>
              ))}
            </select>
          )}
          {running ? (
            <Button onClick={() => api(`/benchmarks/${jobId}/cancel`, {}).catch(fail)}>Stop</Button>
          ) : (
            <Button onClick={start} disabled={blocked}>Run 6 cases now</Button>
          )}
        </div>
      </div>
      <div className="mt-14 space-y-6">
        {error && <Notice tone="fail">{error}</Notice>}
        {running && (
          <Notice tone="info">
            Running: {job.done ?? 0} of {job.total ?? "?"} results. {job.last}
          </Notice>
        )}
        {report && chosen && FINDING[chosen] && <p className="max-w-[46ch] text-balance text-2xl font-semibold tracking-tight sm:text-3xl">{FINDING[chosen]}</p>}
        {report && chosen ? <ReportView report={report} id={chosen} /> : list?.length === 0 && <p className="text-lg text-muted">No benchmark has been run yet.</p>}
      </div>
    </section>
  );
}
