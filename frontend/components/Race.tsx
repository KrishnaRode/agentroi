"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { int, POLICY_LABEL, seconds } from "@/lib/format";
import type { Lane } from "@/lib/reducer";
import { useElapsed, verdict } from "./Lane";

const still = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const UNITS = [10, 20, 50, 100, 200, 500];
const WIDTH = 0.34; // share of the hero each pile may use, which keeps both clear of the diagonal

export const measured = (l?: Lane) => (l?.totals ? l.totals.prompt_tokens + l.totals.output_tokens : 0);

function grid(w: number, h: number) {
  const size = w < 760 ? 10 : Math.min(18, Math.max(13, w / 95));
  const cols = Math.max(4, Math.floor((w * WIDTH) / size));
  return { size, cols, rows: Math.max(1, Math.floor(h / size)) };
}

/** Both sides always share one scale. It grows only when the larger pile would not fit. */
export const blockUnit = (tokens: number, capacity: number) =>
  UNITS.find((u) => Math.ceil(tokens / u) <= capacity) ?? Math.ceil(tokens / capacity);

/** Solid blocks are tokens Ollama reported. Outlined blocks are output still being written. */
function Piles({ left, right, onUnit }: { left?: Lane; right?: Lane; onUnit: (u: number) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const memory = useRef({ unit: 0, births: [[], []] as number[][] });
  const [resized, setResized] = useState(0);
  useEffect(() => {
    const on = () => setResized((n) => n + 1);
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  const tokens = [measured(left), measured(right)] as const;
  const writing = [left?.writing ?? 0, right?.writing ?? 0] as const;
  const [ta, tb] = tokens;
  const [wa, wb] = writing;
  // A blinking block marks the side that is working, since reading a prompt reports no progress.
  const cursor = left?.status === "running" ? 0 : right?.status === "running" ? 1 : -1;

  useEffect(() => {
    const c = ref.current;
    const w = c?.clientWidth ?? 0;
    const h = c?.clientHeight ?? 0;
    if (!c || !w || !h) return;
    const g = c.getContext("2d");
    if (!g) return;
    const d = Math.min(window.devicePixelRatio, 2);
    c.width = w * d;
    c.height = h * d;
    const { size, cols, rows } = grid(w, h);
    const unit = blockUnit(Math.max(ta + wa, tb + wb), cols * rows);
    onUnit(unit);
    const m = memory.current;
    const rescaled = m.unit !== unit;
    m.unit = unit;
    const start = performance.now();
    [ta, tb].forEach((t, side) => {
      const n = Math.ceil(t / unit);
      const born = rescaled && m.births[side]!.length ? [] : m.births[side]!.slice(0, n);
      const quiet = still() || (rescaled && m.births[side]!.length > 0);
      const fresh = n - born.length;
      for (let i = 0; i < fresh; i++) born.push(quiet ? 0 : start + (i / fresh) * Math.min(1300, fresh * 14));
      m.births[side] = born;
    });
    let frame = 0;
    const draw = (now: number) => {
      g.setTransform(d, 0, 0, d, 0, 0);
      g.clearRect(0, 0, w, h);
      let moving = false;
      const at = (side: number, i: number) => {
        const col = i % cols;
        return [side ? w - w * 0.03 - (col + 1) * size : w * 0.03 + col * size, h - size * (1 + Math.floor(i / cols))] as const;
      };
      [wa, wb].forEach((out, side) => {
        g.fillStyle = g.strokeStyle = side ? "#000" : "#fff";
        const born = m.births[side]!;
        born.forEach((b, i) => {
          const p = Math.min(1, Math.max(0, (now - b) / 420));
          if (p < 1) moving = true;
          if (p <= 0) return;
          const [x, y] = at(side, i);
          g.globalAlpha = Math.min(1, p * 2);
          g.fillRect(x, y - (1 - p * p) * h * 0.8, size - 2.5, size - 2.5);
        });
        g.globalAlpha = 1;
        for (let i = born.length; i < born.length + Math.ceil(out / unit); i++) {
          const [x, y] = at(side, i);
          g.strokeRect(x + 0.75, y + 0.75, size - 4, size - 4);
        }
      });
      if (cursor >= 0 && (still() || Math.floor(now / 450) % 2 === 0)) {
        g.fillStyle = cursor ? "#000" : "#fff";
        const [x, y] = at(cursor, m.births[cursor]!.length + Math.ceil((cursor ? wb : wa) / unit));
        g.fillRect(x, y, size - 2.5, size - 2.5);
      }
      if (moving) frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    const blink = cursor >= 0 && !still() ? setInterval(() => (frame = requestAnimationFrame(draw)), 450) : undefined;
    return () => {
      cancelAnimationFrame(frame);
      clearInterval(blink);
    };
  }, [ta, tb, wa, wb, cursor, resized, onUnit]);
  return <canvas ref={ref} aria-hidden className="absolute inset-0 size-full" />;
}

function useCount(target: number) {
  const [shown, setShown] = useState(target);
  const from = useRef(target);
  useEffect(() => {
    const a = from.current;
    if (a === target) return;
    const start = performance.now();
    const length = still() || target < a ? 0 : 1300;
    let frame = 0;
    const tick = (now: number) => {
      const p = length ? Math.min(1, Math.max(0, now - start) / length) : 1;
      from.current = Math.round(a + (target - a) * (1 - (1 - p) ** 3));
      setShown(from.current);
      if (p < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target]);
  return shown;
}

function Side({ lane, name, now, right = false }: { lane?: Lane; name: string; now: () => number; right?: boolean }) {
  const running = lane?.status === "running";
  const elapsed = useElapsed(lane?.startedAt ?? null, running, now);
  const count = useCount(measured(lane));
  const t = lane?.totals;
  return (
    <section aria-label={`${name}, race`} className={right ? "text-right" : ""}>
      <h2 className="text-[clamp(16px,1.6vw,24px)] font-semibold tracking-tight">{name}</h2>
      <p className="num mt-1 text-[clamp(40px,6.4vw,104px)] font-bold leading-none tracking-[-0.05em]">{int(count)}</p>
      <p className="mt-1 text-sm text-[#bdbdbd] sm:text-base">tokens used</p>
      {lane && (
        <p className="num mt-3 text-sm sm:text-base">
          {t?.model_calls ?? 0} model call{t?.model_calls === 1 ? "" : "s"}, {seconds(running ? elapsed : (t?.wall_ms ?? 0))}
          <span className="mt-0.5 block font-semibold">{verdict(lane).short}</span>
        </p>
      )}
    </section>
  );
}

export function Race({
  left,
  right,
  now,
  nav,
  status,
  badge,
  children,
}: {
  left?: Lane;
  right?: Lane;
  now: () => number;
  nav: ReactNode;
  status: string;
  badge?: ReactNode;
  children: ReactNode;
}) {
  const hero = useRef<HTMLElement>(null);
  const [unit, setUnit] = useState(10);
  // The side that is working gets more room. When nothing runs, the edge follows the pointer.
  const lean = left?.status === "running" ? 5 : right?.status === "running" ? -5 : 0;
  useEffect(() => {
    const el = hero.current;
    if (!el) return;
    el.style.setProperty("--seam", `${50 + lean}%`);
    if (lean || still()) return;
    const move = (e: PointerEvent) => el.style.setProperty("--seam", `${50 + (e.clientX / window.innerWidth - 0.5) * 6}%`);
    el.addEventListener("pointermove", move);
    return () => el.removeEventListener("pointermove", move);
  }, [lean]);
  return (
    <section ref={hero} aria-label="Race" className="hero relative isolate flex min-h-svh flex-col overflow-hidden bg-black">
      <div aria-hidden className="hero-white absolute inset-0 -z-10 bg-white" />
      <div className="pointer-events-none relative z-10 text-white mix-blend-difference">
        <div className="flex items-start justify-between gap-6 px-[5vw] pt-6 text-sm sm:text-base">{nav}</div>
        <h1 className="mt-[4vh] text-center text-[clamp(46px,min(9.6vw,16vh),164px)] font-bold leading-[0.92] tracking-[-0.055em]">
          Same task.
          <br />
          Two agents.
        </h1>
        <p aria-live="polite" className="mx-auto mt-5 min-h-[3.2em] max-w-[36ch] text-balance px-6 text-center text-[clamp(16px,1.5vw,22px)] leading-snug">
          {status}
        </p>
        <div className="mt-2 grid grid-cols-2 gap-6 px-[5vw] md:-mt-16">
          <Side lane={left} name={left ? POLICY_LABEL[left.policy] : "Strong model only"} now={now} />
          <Side lane={right} name={right ? POLICY_LABEL[right.policy] : "AgentROI"} now={now} right />
        </div>
      </div>
      <div className="relative z-20 mx-auto flex w-[min(320px,80vw)] flex-col items-center gap-2.5 pt-4 md:absolute md:bottom-12 md:left-1/2 md:w-[25vw] md:-translate-x-1/2 md:pt-0">
        {badge}
        {children}
      </div>
      <div className="relative mt-3 min-h-[100px] flex-1 sm:min-h-[150px] md:mt-4">
        <Piles left={left} right={right} onUnit={setUnit} />
      </div>
      <p className="pointer-events-none relative z-10 flex justify-between px-[3vw] py-2.5 text-xs text-white mix-blend-difference">
        <span>1 block = {unit} tokens</span>
        <span>Outlined: still writing</span>
      </p>
    </section>
  );
}
