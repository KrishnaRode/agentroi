"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { appConfig } from "@/app.config";
import { api, ApiError } from "@/lib/api";
import { POLICY_LABEL, when } from "@/lib/format";
import type { Lane as LaneState, TraceNode } from "@/lib/reducer";
import type { ModelsResponse, Policy, RunConfig, RunSummary, Scenario, ToolInfo } from "@/lib/types";
import { useRun } from "@/lib/useRun";
import { Benchmark } from "./Benchmark";
import { Inspector } from "./Inspector";
import { KIND, Lane, Mark } from "./Lane";
import { Race } from "./Race";
import { headline, Results } from "./Results";
import { Settings } from "./Settings";
import { Button, Notice } from "./ui";

const CTA =
  "on-seam w-full whitespace-nowrap rounded-full bg-white px-4 py-4 text-xl font-bold text-black transition active:scale-[0.97] disabled:cursor-not-allowed disabled:text-[#777]";

const PRINCIPLES = [
  ["Code goes first.", "Totals, duplicates and gaps are exact SQL. If that settles the case, no model is called."],
  ["The model reads less.", "It gets only the log lines that could explain the gap. The rest is left out, and the trace says why."],
  ["Every answer is checked.", "An answer the evidence does not support is rejected. The reason is on screen."],
] as const;

/** One plain sentence about what a side is doing, from its newest recorded node. */
function activity(lane: LaneState): string {
  const who = POLICY_LABEL[lane.policy];
  const node = Object.values(lane.steps).flatMap((s) => s.nodes).findLast((n) => n.status === "running");
  if (node?.kind === "strong" || node?.kind === "small")
    return `${who}: the ${node.kind === "strong" ? "big" : "small"} model is ${lane.writing ? "writing" : "reading"}.`;
  return node ? `${who}: running ${node.title} in SQL.` : `${who}: code is checking the work.`;
}

interface Catalogue {
  scenarios: Scenario[];
  tools: ToolInfo[];
}

export function Workbench() {
  const [catalogue, setCatalogue] = useState<Catalogue | null>(null);
  const [models, setModels] = useState<ModelsResponse | null>(null);
  const [config, setConfig] = useState<RunConfig | null>(null);
  const [scenarioId, setScenarioId] = useState("ambiguous");
  const [challenger, setChallenger] = useState<Policy>("optimized");
  const [settings, setSettings] = useState(false);
  const [saved, setSaved] = useState<{ path: string; run: RunSummary }[]>([]);
  const [node, setNode] = useState<TraceNode | null>(null);
  const [runError, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const error = runError ?? loadError;
  const [starting, setStarting] = useState(false);
  const [benchmarkBusy, setBenchmarkBusy] = useState(false);
  const { active, reconnecting, start, cancel, retry, showSaved, clear } = useRun();

  const load = useCallback(async () => {
    try {
      const [c, m, runs, replays] = await Promise.all([
        api<Catalogue>("/scenarios"),
        api<ModelsResponse>("/models"),
        api<RunSummary[]>("/runs"),
        api<{ id: string; run: RunSummary }[]>("/replays"),
      ]);
      setLoadError(null);
      setCatalogue(c);
      setModels(m);
      setConfig((old) => old ?? m.defaults);
      setSaved([
        ...runs.filter((r) => r.status !== "running").map((run) => ({ path: `/runs/${run.id}/export`, run })),
        ...replays.map((r) => ({ path: `/replays/${r.id}`, run: r.run })),
      ]);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  const finished = active?.state.finished ?? true;
  useEffect(() => {
    if (finished) void load();
  }, [load, finished]);

  // Until the backend answers once, keep trying, so opening the page early is harmless.
  const connected = !!catalogue;
  useEffect(() => {
    if (connected) return;
    const t = setInterval(() => void load(), 3000);
    return () => clearInterval(t);
  }, [connected, load]);

  // The page opens on a recorded real run, labelled REPLAY, so the race is visible before anyone clicks.
  const opened = useRef(false);
  const firstReplay = saved.find((x) => x.path.startsWith("/replays/"))?.path;
  useEffect(() => {
    if (opened.current || !firstReplay) return;
    opened.current = true;
    void showSaved(firstReplay).catch(() => {});
  }, [firstReplay, showSaved]);

  const clock = active?.clock ?? null;
  const now = useCallback(() => (clock ? clock.base + (Date.now() - clock.real) * clock.speed : Date.now()), [clock]);

  const attempt = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      if (e instanceof ApiError && e.code !== "busy") void load();
    }
  };

  const missing = useMemo(() => {
    if (!models?.reachable || !config) return [];
    const have = new Set(models.models.flatMap((m) => [m.name, m.name.replace(/:latest$/, "")]));
    return [...new Set([config.small_model, config.strong_model])].filter((m) => !have.has(m));
  }, [models, config]);

  const playing = !!active?.replay && !finished;
  const running = !!active && !finished && !active.replay;
  const scenario = catalogue?.scenarios.find((s) => s.id === (active?.summary.scenario_id ?? scenarioId));
  const ready = !!models?.reachable && missing.length === 0;
  const closeNode = useCallback(() => setNode(null), []);
  const calibrated = models?.calibration;
  const canCalibrate =
    !!calibrated?.matches_defaults &&
    config?.small_model === calibrated.artifact?.small_model &&
    config?.strong_model === calibrated.artifact?.strong_model;
  const lanes = active
    ? active.summary.policies
        .map((p) => active.state.lanes[p])
        .filter((l) => !!l)
        // A side that never got its turn before the race was stopped is not still waiting.
        .map((l) => (finished && l.status === "waiting" ? { ...l, status: "cancelled" as const } : l))
    : [];
  const [left, right] = lanes;

  const run = (id = scenarioId) =>
    attempt(async () => {
      if (!config) return;
      setStarting(true);
      setNode(null);
      try {
        await start(id, ["baseline", canCalibrate ? challenger : "optimized"], config);
      } finally {
        setStarting(false);
      }
    });

  const both = finished && left?.result && right?.result && left.status !== "cancelled" && right.status !== "cancelled";

  const status = (() => {
    if (error) return error;
    if (!active) {
      if (models && !models.reachable) return "Ollama is not running. Start it to race live.";
      if (missing.length) return `Install ${missing.join(" and ")} to race live.`;
      return "One data incident, solved two ways. AgentROI puts code first and gives the model less to read.";
    }
    if (active.state.error) return active.state.error;
    if (both) return headline(left, right);
    if (finished) return "The race was stopped before both agents finished.";
    const working = [right, left].find((l) => l?.status === "running");
    return working ? activity(working) : "Getting ready";
  })();

  return (
    <main>
      <Race
        left={left}
        right={right}
        now={now}
        status={status}
        nav={
          <>
            <p className="font-semibold">
              {appConfig.name}
              <span className="block text-xs font-normal text-[#bdbdbd] sm:text-sm">{appConfig.idea}</span>
            </p>
            <p className="text-right">
              {appConfig.series}
              <span className="block text-xs text-[#bdbdbd] sm:text-sm">
                {!models ? (error ? "Reconnecting" : "Connecting") : ready ? "Models ready, running locally" : models.reachable ? "Model missing" : "Ollama is not running"}
              </span>
            </p>
          </>
        }
        badge={
          active?.replay && (
            <p className="on-seam rounded-2xl bg-black px-4 py-2 text-center text-xs text-white">
              <strong className="text-sm">REPLAY</strong>
              {clock && clock.speed > 1 && ` at ${clock.speed}x speed`}
              <br />
              Real run from {when(active.summary.created_at)}
            </p>
          )
        }
      >
        {catalogue && config && models && (
          <>
            <select
              aria-label="Choose an incident"
              className="on-seam w-full rounded-full bg-white px-2 py-3 text-center text-[15px] font-medium text-black [color-scheme:light] disabled:text-[#555]"
              value={scenario?.id}
              disabled={running}
              onChange={(e) => {
                clear();
                setNode(null);
                setScenarioId(e.target.value);
              }}
            >
              {catalogue.scenarios.map((s) => (
                <option key={s.id} value={s.id}>{s.label.endsWith("incident") ? s.label : `${s.label} incident`}</option>
              ))}
            </select>
            {running ? (
              <button type="button" className={CTA} onClick={() => attempt(cancel)}>Cancel run</button>
            ) : (
              <button type="button" className={CTA} onClick={() => run(scenario?.id)} disabled={!ready || starting || benchmarkBusy}>
                {starting ? "Starting" : active?.replay ? "Race them live" : active ? "Race again" : "Race them"}
              </button>
            )}
            <button
              type="button"
              className="on-seam rounded-full bg-black px-5 py-2 text-sm text-white disabled:opacity-60"
              onClick={() => setSettings(true)}
              disabled={running}
            >
              Settings
            </button>
          </>
        )}
      </Race>

      <div className="space-y-3 px-[5vw] empty:hidden">
        {error && (
          <Notice tone="fail">
            {error} <Button tone="quiet" onClick={() => { setError(null); void load(); }}>Check again</Button>
          </Notice>
        )}
        {models && !models.reachable && (
          <Notice tone="warn">
            Start Ollama, then check again: <code className="font-mono">ollama serve</code>. There is no cloud fallback. Saved runs still open below.{" "}
            <Button tone="quiet" onClick={load}>Check again</Button>
          </Notice>
        )}
        {missing.length > 0 && (
          <Notice tone="warn">
            Install the missing model, or pick another one in Settings:{" "}
            {missing.map((m) => <code key={m} className="mr-3 font-mono">ollama pull {m}</code>)}
            <Button tone="quiet" onClick={load}>Check again</Button>
          </Notice>
        )}
        {reconnecting && <Notice tone="warn">Connection lost. Reconnecting; no events will be missed.</Notice>}
      </div>

      {catalogue && config && models ? (
        <>
          <section aria-label="Incident" className="bg-black px-[5vw] py-[14vh]">
            <h2 className="rise max-w-[16ch] text-balance text-[clamp(38px,6vw,96px)] font-bold leading-[0.96] tracking-[-0.045em]">{scenario?.title}</h2>
            <div className="mt-8 grid gap-x-[5vw] gap-y-5 text-lg text-muted lg:grid-cols-2">
              <p className="max-w-[44ch]">{scenario?.summary}</p>
              <p className="max-w-[52ch]">
                Each agent must find every affected day, prove the cause and recommend a safe fix. &quot;The evidence does not explain this&quot; can be the right answer.
              </p>
            </div>
          </section>

          {active ? (
            <section aria-label="Execution">
              <div className="flex flex-wrap items-center justify-between gap-x-10 gap-y-4 border-t border-line-soft px-[5vw] py-6 text-sm text-muted">
                <p>
                  {active.replay && <strong className="mr-3 rounded bg-white px-2 py-0.5 text-black">REPLAY</strong>}
                  {active.replay ? "Recorded " : "Started "}
                  {when(active.summary.created_at)}, {active.summary.config.small_model} and {active.summary.config.strong_model}. They run one after the other, so neither slows the other down.
                  {active.summary.config.fault !== "none" && <strong className="ml-2 text-white">Test fault injected.</strong>}
                </p>
                <ul className="flex flex-wrap gap-x-5 gap-y-2">
                  {(["code", "tool", "small", "strong", "gate", "escalation"] as const).map((k) => (
                    <li key={k} className="flex items-center gap-2">
                      <Mark kind={k} /> {KIND[k]}
                    </li>
                  ))}
                </ul>
              </div>
              <div className="lanes">
                {lanes.map((l, i) => (
                  <Lane
                    key={l.policy}
                    lane={l}
                    now={now}
                    paper={i === 1}
                    selected={node?.id ?? null}
                    onSelect={setNode}
                    onRetry={!active.replay && finished && ready ? () => attempt(() => retry(l.policy)) : undefined}
                  />
                ))}
              </div>
              {both && <Results base={left} other={right} config={active.summary.config} runId={active.summary.id} replay={active.replay} />}
            </section>
          ) : null}

          <section aria-label="How AgentROI decides" className="grid lg:grid-cols-3">
            {PRINCIPLES.map(([title, text], i) => (
              <article key={title} className={`flex min-h-[56vh] flex-col justify-end px-[5vw] py-[8vh] lg:px-[4vw] ${["bg-[#1c1c1c]", "paper", "bg-black"][i]}`}>
                <h2 className="rise text-balance text-[clamp(34px,4.2vw,68px)] font-bold leading-[0.98] tracking-[-0.04em]">{title}</h2>
                <p className="mt-6 max-w-[30ch] text-lg text-muted">{text}</p>
              </article>
            ))}
          </section>

          <Benchmark config={config} blocked={!ready || running || starting} onBusy={setBenchmarkBusy} />

          <div className="space-y-6 border-t border-line-soft px-[5vw] py-14 text-[15px]">
            {!running && !playing && saved.length > 0 && (
              <details>
                <summary className="cursor-pointer text-muted hover:text-ink">Saved runs ({saved.length})</summary>
                <ul className="mt-3 divide-y divide-line-soft">
                  {saved.map(({ path, run: r }) => (
                    <li key={path}>
                      <button
                        type="button"
                        className="flex w-full flex-wrap gap-x-6 px-2 py-3 text-left hover:bg-panel-hover"
                        onClick={() => {
                          setNode(null);
                          window.scrollTo({ top: 0 });
                          void attempt(() => showSaved(path));
                        }}
                      >
                        <span className="w-28 font-semibold">{catalogue.scenarios.find((s) => s.id === r.scenario_id)?.label ?? r.scenario_id}</span>
                        <span className="text-muted">{r.policies.map((p) => POLICY_LABEL[p]).join(" and ")}</span>
                        <span className="num text-faint sm:ml-auto">{when(r.created_at)}, {r.status}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <details>
              <summary className="cursor-pointer text-muted hover:text-ink">Read-only tools both agents can use ({catalogue.tools.length})</summary>
              <ul className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {catalogue.tools.map((t) => (
                  <li key={t.name}>
                    <span className="block font-mono text-sm">{t.name}</span>
                    <span className="text-muted">
                      {t.description}
                      {t.untrusted_output && " Its text is treated as untrusted."}
                    </span>
                  </li>
                ))}
              </ul>
            </details>
            <p className="text-faint">All data is synthetic and generated from a fixed seed. {appConfig.series}: {appConfig.seriesLine}</p>
          </div>
          <Settings
            open={settings}
            onClose={() => setSettings(false)}
            config={config}
            onChange={setConfig}
            models={models}
            challenger={canCalibrate ? challenger : "optimized"}
            onChallenger={setChallenger}
            canCalibrate={canCalibrate}
          />
        </>
      ) : (
        !error && <p className="px-[5vw] py-14 text-muted" role="status">Connecting to the local backend</p>
      )}
      {node && <Inspector node={lanes.flatMap((l) => Object.values(l.steps).flatMap((s) => s.nodes)).find((n) => n.id === node.id) ?? node} onClose={closeNode} />}
    </main>
  );
}
