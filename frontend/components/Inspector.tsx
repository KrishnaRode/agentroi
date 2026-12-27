"use client";

import { useEffect, useRef } from "react";
import type { TraceNode } from "@/lib/reducer";
import type { Check } from "@/lib/types";
import { KIND, Mark } from "./Lane";
import { Button } from "./ui";

const show = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v, null, 2));

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="border-t border-line-soft px-5 py-4">
      <h4 className="mb-2 text-sm font-semibold">{title}</h4>
      {children}
    </section>
  );
}

function Pre({ value }: { value: unknown }) {
  return (
    <pre tabIndex={0} className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-xl bg-inset p-3 font-mono text-xs leading-relaxed text-muted">
      {show(value)}
    </pre>
  );
}

function Pairs({ items }: { items: [string, unknown][] }) {
  return (
    <dl className="num grid grid-cols-[auto_1fr] gap-x-5 gap-y-1 text-sm">
      {items.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="break-words">{v === null || v === undefined ? "not reported" : show(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

const ms = (v: unknown) => (typeof v === "number" ? `${Math.round(v).toLocaleString("en-US")} ms` : null);

/** Shows the recorded facts behind one node. It adds no interpretation. */
export function Inspector({ node, onClose }: { node: TraceNode; onClose: () => void }) {
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    panel.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [node.id, onClose]);

  /* eslint-disable @typescript-eslint/no-explicit-any -- recorded payloads, displayed as they are */
  const f = node.facts as Record<string, any>;
  const { route, context, usage, tool, validation, output, attempt, call } = f;
  /* eslint-enable */
  const rest = ["failure", "escalation", "limit", "blocked", "probe", "fault"].filter((k) => f[k]);
  return (
    <aside
      ref={panel}
      tabIndex={-1}
      aria-label="Step details"
      className="fixed inset-x-0 bottom-0 z-40 max-h-[78vh] overflow-y-auto rounded-t-2xl border border-line bg-panel outline-none sm:inset-y-0 sm:left-auto sm:right-0 sm:max-h-none sm:w-[460px] sm:rounded-none"
    >
      <header className="sticky top-0 flex items-start justify-between gap-4 bg-panel px-5 py-4">
        <div className="min-w-0">
          <p className="flex items-center gap-2.5 text-sm text-muted">
            <Mark kind={node.kind} failed={node.status === "failed"} /> {KIND[node.kind]}
          </p>
          <h3 className="break-words mt-1 text-2xl font-bold tracking-tight">{node.title}</h3>
          {node.detail && <p className="mt-1 text-sm text-muted">{node.detail}</p>}
        </div>
        <Button tone="plain" onClick={onClose}>
          Close
        </Button>
      </header>
      {route && (
        <Block title="Why this route">
          <p className="mb-2 text-sm">{route.why}</p>
          <Pairs
            items={[
              ["Reason codes", route.selection_reason_codes.join(", ")],
              ["Budget left", `${route.budget_remaining.model_calls} calls, ${route.budget_remaining.tokens} tokens, ${route.budget_remaining.seconds} s`],
              ...(attempt ? ([["Attempt", attempt]] as [string, unknown][]) : []),
            ]}
          />
          {route.candidate_summary.length > 0 && (
            <div className="mt-3">
              <Pre value={route.candidate_summary} />
            </div>
          )}
        </Block>
      )}
      {usage && (
        <Block title="Reported by Ollama">
          <Pairs
            items={[
              ["Prompt tokens", usage.prompt_tokens],
              ["Output tokens", usage.output_tokens],
              ["Prompt evaluation", ms(usage.prompt_eval_ms)],
              ["Generation", ms(usage.eval_ms)],
              ["Model load", ms(usage.load_ms)],
              ["Start", usage.cold_start === null ? null : usage.cold_start ? "cold" : "warm"],
              ["Wall time", ms(usage.wall_ms)],
            ]}
          />
        </Block>
      )}
      {output && (
        <Block title="Model output">
          <Pre value={output} />
        </Block>
      )}
      {validation && (
        <Block title="Checks">
          <ul className="space-y-2 text-sm">
            {(validation.checks as Check[]).map((c, i) => (
              <li key={i} className="flex gap-3">
                <span className={c.passed ? "text-faint" : "font-bold"}>{c.passed ? "Pass" : "Fail"}</span>
                <span className="min-w-0">
                  {c.name.replaceAll("_", " ")}
                  {c.detail && <span className="block break-words text-xs text-muted">{c.detail}</span>}
                </span>
              </li>
            ))}
          </ul>
        </Block>
      )}
      {context && (
        <Block title="Evidence sent to the model">
          <Pairs
            items={[
              ["Mode", context.mode === "compact" ? "only lines that could matter" : "everything about this pipeline"],
              ["Estimated size", `${context.estimated_tokens} tokens`],
              ...Object.entries((context.omitted ?? {}) as Record<string, string[]>).map(
                ([why, ids]) => [`Left out: ${why}`, `${ids.length} lines`] as [string, unknown],
              ),
            ]}
          />
          <div className="mt-3">
            <Pre value={context.text} />
          </div>
        </Block>
      )}
      {tool && (
        <Block title={tool.untrusted ? "Result (untrusted text)" : "Result"}>
          <Pairs
            items={[
              ["Arguments", call?.args ?? {}],
              ["Time", `${(tool.elapsed_ms as number).toFixed(1)} ms`],
            ]}
          />
          <div className="mt-3">
            <Pre value={(tool.items as unknown[]).map((r) => JSON.stringify(r)).join("\n")} />
          </div>
        </Block>
      )}
      {rest.map((k) => (
        <Block key={k} title="Recorded event">
          <Pre value={f[k]} />
        </Block>
      ))}
    </aside>
  );
}
