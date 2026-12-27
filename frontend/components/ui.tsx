import type { ButtonHTMLAttributes, ReactNode } from "react";

export function Button({
  tone = "plain",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: "primary" | "plain" | "quiet" }) {
  const tones = {
    primary: "bg-ink text-bg font-semibold px-6 py-3",
    plain: "border border-line hover:border-ink px-5 py-2.5",
    quiet: "underline decoration-line underline-offset-4 hover:decoration-ink px-1 py-1",
  };
  return (
    <button
      type="button"
      className={`rounded-full text-[15px] transition active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-45 ${tones[tone]} ${className}`}
      {...props}
    />
  );
}

/** A term with its definition on hover and on keyboard focus. */
export function Term({ children, tip }: { children: ReactNode; tip: string }) {
  return (
    <span tabIndex={0} className="group relative cursor-help underline decoration-line decoration-dotted underline-offset-4">
      {children}
      <span
        role="tooltip"
        className="pointer-events-none absolute bottom-full left-0 z-30 mb-2 hidden w-64 rounded-xl bg-ink p-3 text-left font-sans text-xs font-normal leading-relaxed text-bg group-hover:block group-focus:block"
      >
        {tip}
      </span>
    </span>
  );
}

export function Notice({ tone, children }: { tone: "warn" | "fail" | "info"; children: ReactNode }) {
  return (
    <div
      role={tone === "fail" ? "alert" : "status"}
      className={`rounded-2xl px-5 py-4 text-[15px] ${tone === "info" ? "bg-inset" : "bg-ink text-bg"}`}
    >
      {children}
    </div>
  );
}
