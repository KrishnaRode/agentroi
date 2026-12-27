"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, apiUrl } from "./api";
import { applyEvent, newRun, type RunState } from "./reducer";
import type { Policy, Replay, RunConfig, RunEvent, RunSummary } from "./types";

export interface ActiveRun {
  summary: RunSummary;
  state: RunState;
  /** Set when a saved run is shown. Nothing on screen is live then. */
  replay: boolean;
  /** Maps real time to recorded time while a saved run plays back. Null for a live run. */
  clock: { base: number; real: number; speed: number } | null;
}

const PLAYBACK_MS = 14000;

export function useRun() {
  const [active, setActive] = useState<ActiveRun | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const source = useRef<EventSource | null>(null);
  const player = useRef<ReturnType<typeof setInterval> | null>(null);

  const close = useCallback(() => {
    source.current?.close();
    source.current = null;
    if (player.current) clearInterval(player.current);
    player.current = null;
    setReconnecting(false);
  }, []);
  useEffect(() => close, [close]);

  const listen = useCallback(
    (runId: string, after: number) => {
      close();
      const es = new EventSource(apiUrl(`/runs/${runId}/events?after=${after}`));
      source.current = es;
      es.onopen = () => setReconnecting(false);
      es.onerror = () => setReconnecting(true); // the browser retries with Last-Event-ID
      es.onmessage = (m) => {
        const event = JSON.parse(m.data) as RunEvent;
        setActive((a) => (a && a.summary.id === runId ? { ...a, state: applyEvent(a.state, event) } : a));
      };
      es.addEventListener("end", () => {
        close();
        setActive((a) => (a && a.summary.id === runId ? { ...a, state: { ...a.state, finished: true } } : a));
      });
    },
    [close],
  );

  const start = useCallback(
    async (scenarioId: string, policies: Policy[], config: RunConfig) => {
      const summary = await api<RunSummary>("/runs", { scenario_id: scenarioId, policies, config });
      setActive({ summary, state: newRun(policies), replay: false, clock: null });
      listen(summary.id, 0);
    },
    [listen],
  );

  const cancel = useCallback(async () => {
    if (active) await api(`/runs/${active.summary.id}/cancel`, {});
  }, [active]);

  const retry = useCallback(
    async (policy: Policy) => {
      if (!active) return;
      await api(`/runs/${active.summary.id}/retry`, { policy });
      setActive((a) => a && { ...a, state: { ...a.state, finished: false } });
      listen(active.summary.id, active.state.lastSeq);
    },
    [active, listen],
  );

  /** Plays a saved run from its recorded events and timestamps, faster than it happened. */
  const showSaved = useCallback(
    async (path: string) => {
      const { run, events } = await api<Replay>(path);
      close();
      const base = Date.parse(events[0]?.ts ?? "");
      const total = Date.parse(events.at(-1)?.ts ?? "") - base;
      const speed = Math.max(1, Math.round(total / PLAYBACK_MS));
      const all = () => ({ ...events.reduce(applyEvent, newRun(run.policies)), finished: true });
      if (!(total > 0) || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
        setActive({ summary: run, state: all(), replay: true, clock: null });
        return;
      }
      const clock = { base, real: Date.now(), speed };
      setActive({ summary: run, state: newRun(run.policies), replay: true, clock });
      let next = 0;
      player.current = setInterval(() => {
        const now = base + (Date.now() - clock.real) * speed;
        const due: RunEvent[] = [];
        while (next < events.length && Date.parse(events[next]!.ts) <= now) due.push(events[next++]!);
        const done = next >= events.length;
        if (done && player.current) clearInterval(player.current);
        if (!due.length) return;
        setActive((a) => {
          if (a?.clock !== clock) return a;
          const state = due.reduce(applyEvent, a.state);
          return { ...a, state: { ...state, finished: done } };
        });
      }, 80);
    },
    [close],
  );

  const clear = useCallback(() => {
    close();
    setActive(null);
  }, [close]);

  return { active, reconnecting, start, cancel, retry, showSaved, clear };
}
