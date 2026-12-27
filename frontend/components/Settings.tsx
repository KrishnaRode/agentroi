"use client";

import { useEffect, useRef } from "react";
import type { ModelsResponse, Policy, RunConfig } from "@/lib/types";
import { Button } from "./ui";

const field = "mt-1 w-full rounded-xl border border-line bg-inset px-3 py-2 text-sm";

export function Settings({
  open,
  onClose,
  config,
  onChange,
  models,
  challenger,
  onChallenger,
  canCalibrate,
}: {
  open: boolean;
  onClose: () => void;
  config: RunConfig;
  onChange: (c: RunConfig) => void;
  models: ModelsResponse;
  challenger: Policy;
  onChallenger: (p: Policy) => void;
  canCalibrate: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open) ref.current?.showModal();
    else ref.current?.close();
  }, [open]);

  const set = <K extends keyof RunConfig>(key: K, value: RunConfig[K]) => onChange({ ...config, [key]: value });
  const number = (key: "max_model_calls" | "deadline_s" | "token_budget" | "quality_threshold", label: string, min: number, max: number, step = 1, hint = "") => (
    <label className="block text-sm">
      {label}
      <input
        type="number"
        className={field}
        min={min}
        max={max}
        step={step}
        value={config[key]}
        onChange={(e) => e.target.value !== "" && set(key, Math.min(max, Math.max(min, Number(e.target.value))))}
      />
      {hint && <span className="mt-1 block text-xs text-faint">{hint}</span>}
    </label>
  );
  const picker = (key: "small_model" | "strong_model", label: string) => (
    <label className="block text-sm">
      {label}
      <select className={field} value={config[key]} onChange={(e) => set(key, e.target.value)}>
        {!models.models.some((m) => m.name === config[key]) && <option value={config[key]}>{config[key]} (not installed)</option>}
        {models.models.map((m) => (
          <option key={m.name} value={m.name}>
            {m.name}
            {m.parameter_size ? `, ${m.parameter_size}` : ""}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-labelledby="settings-title"
      className="m-auto w-[min(560px,calc(100vw-2rem))] rounded-3xl border border-line bg-panel p-0 text-ink backdrop:bg-black/70"
    >
      <form method="dialog" className="space-y-5 p-6">
        <div>
          <h2 id="settings-title" className="text-3xl font-bold tracking-tight">Race rules</h2>
          <p className="mt-1 text-sm text-muted">Both sides run under the same limits, enforced in code.</p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          {picker("small_model", "Economical model")}
          {picker("strong_model", "Stronger model")}
          <label className="block text-sm sm:col-span-2">
            How AgentROI picks a route
            <select className={field} value={challenger} onChange={(e) => onChallenger(e.target.value as Policy)}>
              <option value="optimized">Fixed rules</option>
              <option value="calibrated" disabled={!canCalibrate}>
                Measured on calibration cases{canCalibrate ? "" : " (not measured for these models)"}
              </option>
            </select>
          </label>
          {number("max_model_calls", "Most model calls per side", 0, 12)}
          {number("deadline_s", "Time limit per side, seconds", 5, 900)}
          {number("token_budget", "Token budget per side", 1000, 200000, 1000)}
          {number("quality_threshold", "Quality needed in calibration", 0.5, 0.99, 0.01, "Used only by the calibrated policy.")}
          <label className="block text-sm">
            Machine cost, USD per hour
            <input
              type="number"
              className={field}
              min={0}
              max={100}
              step={0.01}
              placeholder="Not set"
              value={config.hourly_rate_usd ?? ""}
              onChange={(e) => set("hourly_rate_usd", e.target.value === "" ? null : Math.min(100, Math.max(0, Number(e.target.value))))}
            />
            <span className="mt-1 block text-xs text-faint">Optional. Adds an estimated cost, labelled as such.</span>
          </label>
          <label className="block text-sm">
            Test fault
            <select className={field} value={config.fault} onChange={(e) => set("fault", e.target.value as RunConfig["fault"])}>
              <option value="none">None</option>
              <option value="malformed_small">Cut the small model&apos;s answer in half</option>
              <option value="tool_error">Fail the first tool call once</option>
            </select>
            <span className="mt-1 block text-xs text-faint">Shows recovery. Faults are marked in the trace.</span>
          </label>
        </div>
        <p className="rounded-xl bg-inset px-4 py-3 text-sm text-muted">
          Local only. This version has no cloud provider, so prompts stay on this machine and nothing falls back to a paid API.
        </p>
        <div className="flex justify-between">
          <Button tone="quiet" onClick={() => onChange(models.defaults)}>Restore defaults</Button>
          <Button tone="primary" type="submit">Done</Button>
        </div>
      </form>
    </dialog>
  );
}
