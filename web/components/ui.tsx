"use client";

import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import type { Stage } from "@/lib/api";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

export function Card({ className, children, ...rest }: ComponentProps<"div">) {
  return (
    <div className={cx("rounded-xl border border-line bg-panel shadow-card", className)} {...rest}>
      {children}
    </div>
  );
}

export function CardHeader({ title, sub, right, icon }: { title: ReactNode; sub?: ReactNode; right?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-line-2 px-5 py-3.5">
      <div className="flex min-w-0 items-start gap-2.5">
        {icon && <div className="mt-0.5 text-muted">{icon}</div>}
        <div className="min-w-0">
          <div className="text-[13.5px] font-semibold text-ink">{title}</div>
          {sub && <div className="mt-0.5 text-[12.5px] text-muted">{sub}</div>}
        </div>
      </div>
      {right}
    </div>
  );
}

type Tone = "neutral" | "brand" | "green" | "amber" | "red" | "blue" | "violet" | "dark";
const TONE: Record<Tone, string> = {
  neutral: "bg-slate-100 text-slate-700 ring-slate-200",
  brand: "bg-brand-50 text-brand-600 ring-brand-100",
  green: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  amber: "bg-amber-50 text-amber-800 ring-amber-200",
  red: "bg-rose-50 text-rose-700 ring-rose-200",
  blue: "bg-sky-50 text-sky-700 ring-sky-200",
  violet: "bg-violet-50 text-violet-700 ring-violet-200",
  dark: "bg-slate-900 text-white ring-slate-900",
};

export function Badge({ tone = "neutral", children, className, dot }: { tone?: Tone; children: ReactNode; className?: string; dot?: boolean }) {
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-[11.5px] font-medium ring-1 ring-inset", TONE[tone], className)}>
      {dot && <span className="h-1.5 w-1.5 rounded-full bg-current opacity-80" />}
      {children}
    </span>
  );
}

/** Marks something a fixed rule decides (policy or TBO's limits), as opposed to the copilot's suggestion. */
export function RuleChip({ children = "Rule" }: { children?: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-[5px] bg-slate-900 px-1.5 py-[1px] text-[10px] font-semibold uppercase tracking-wide text-white">
      {children}
    </span>
  );
}

export function AiChip({ children = "Copilot" }: { children?: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-[5px] bg-brand-50 px-1.5 py-[1px] text-[10px] font-semibold uppercase tracking-wide text-brand-600 ring-1 ring-inset ring-brand-100">
      ✦ {children}
    </span>
  );
}

const STAGE: Record<Stage, { label: string; tone: Tone }> = {
  brief: { label: "New brief", tone: "neutral" },
  quoted: { label: "Quoted", tone: "blue" },
  approve: { label: "Needs approval", tone: "amber" },
  booked: { label: "Booked", tone: "green" },
  disrupted: { label: "Disrupted", tone: "red" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function StagePill({ stage }: { stage: Stage }) {
  const s = STAGE[stage];
  return <Badge tone={s.tone} dot>{s.label}</Badge>;
}

type BtnVariant = "primary" | "secondary" | "ghost" | "danger" | "dark";
const BTN: Record<BtnVariant, string> = {
  primary: "bg-brand text-white shadow-sm hover:bg-brand-600 disabled:bg-brand/50",
  secondary: "bg-white text-ink ring-1 ring-inset ring-line shadow-sm hover:bg-slate-50 disabled:text-faint",
  ghost: "text-ink-2 hover:bg-slate-100 disabled:text-faint",
  danger: "bg-rose-600 text-white hover:bg-rose-700",
  dark: "bg-slate-900 text-white hover:bg-slate-800 disabled:bg-slate-400",
};

export function Button({ variant = "secondary", size = "md", className, ...rest }: ComponentProps<"button"> & { variant?: BtnVariant; size?: "sm" | "md" | "lg" }) {
  const sz = size === "sm" ? "h-7 px-2.5 text-[12.5px]" : size === "lg" ? "h-10 px-4 text-[14px]" : "h-8.5 px-3 text-[13px]";
  return (
    <button
      className={cx("inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-medium transition-colors", sz, BTN[variant], className)}
      {...rest}
    />
  );
}

export function ButtonLink({ variant = "secondary", className, ...rest }: ComponentProps<typeof Link> & { variant?: BtnVariant }) {
  return (
    <Link
      className={cx("inline-flex h-8.5 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg px-3 text-[13px] font-medium transition-colors", BTN[variant], className)}
      {...rest}
    />
  );
}

export function Stat({ label, value, sub, icon, accent }: { label: string; value: ReactNode; sub?: ReactNode; icon?: ReactNode; accent?: string }) {
  return (
    <Card className="px-4.5 py-4">
      <div className="flex items-center justify-between text-[12.5px] font-medium text-muted">
        {label}
        {icon && <span className={cx("grid h-7 w-7 place-items-center rounded-lg", accent ?? "bg-slate-100 text-slate-600")}>{icon}</span>}
      </div>
      <div className="tnum mt-1.5 text-[26px] font-semibold tracking-tight text-ink">{value}</div>
      {sub && <div className="mt-1 text-[12.5px] text-muted">{sub}</div>}
    </Card>
  );
}

export function Meter({ value, max, tone = "brand", className }: { value: number; max: number; tone?: "brand" | "green" | "amber" | "red"; className?: string }) {
  const pct = Math.max(0, Math.min(100, (value / Math.max(1, max)) * 100));
  const c = { brand: "bg-brand", green: "bg-emerald-500", amber: "bg-amber-500", red: "bg-rose-500" }[tone];
  return (
    <div className={cx("h-1.5 w-full overflow-hidden rounded-full bg-slate-100", className)}>
      <div className={cx("h-full rounded-full transition-[width] duration-500", c)} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: { id: T; label: string; count?: number }[] }) {
  return (
    <div className="flex gap-1 border-b border-line">
      {items.map((it) => (
        <button
          key={it.id}
          onClick={() => onChange(it.id)}
          className={cx(
            "relative -mb-px flex items-center gap-1.5 px-3 py-2.5 text-[13px] font-medium transition-colors",
            value === it.id ? "text-ink after:absolute after:inset-x-2 after:bottom-0 after:h-[2px] after:rounded-full after:bg-ink" : "text-muted hover:text-ink",
          )}
        >
          {it.label}
          {it.count != null && <span className="tnum rounded-full bg-slate-100 px-1.5 text-[11px] text-slate-600">{it.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Empty({ icon, title, body, action }: { icon?: ReactNode; title: string; body?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-line bg-white/60 px-6 py-12 text-center">
      {icon && <div className="mb-3 grid h-10 w-10 place-items-center rounded-full bg-slate-100 text-slate-500">{icon}</div>}
      <div className="text-[14px] font-semibold">{title}</div>
      {body && <div className="mt-1 max-w-sm text-[13px] text-muted">{body}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-md bg-slate-200/70", className)} />;
}

export function Avatar({ text, className }: { text: string; className?: string }) {
  return (
    <span className={cx("grid h-7 w-7 shrink-0 place-items-center rounded-full bg-gradient-to-br from-slate-200 to-slate-300 text-[10.5px] font-semibold text-slate-700 ring-2 ring-white", className)}>
      {text}
    </span>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="rounded border border-line bg-white px-1.5 py-px font-sans text-[10.5px] font-medium text-muted shadow-[0_1px_0_#e5e7eb]">{children}</kbd>;
}

export function PageHeader({ title, sub, right, crumb }: { title: ReactNode; sub?: ReactNode; right?: ReactNode; crumb?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        {crumb && <div className="mb-1.5 text-[12.5px] text-muted">{crumb}</div>}
        <h1 className="text-[22px] font-semibold tracking-tight text-ink">{title}</h1>
        {sub && <p className="mt-1 text-[13.5px] text-muted">{sub}</p>}
      </div>
      {right && <div className="flex items-center gap-2">{right}</div>}
    </div>
  );
}

export function Callout({ tone = "neutral", icon, title, children, action }: { tone?: "neutral" | "amber" | "brand" | "red" | "green"; icon?: ReactNode; title?: ReactNode; children?: ReactNode; action?: ReactNode }) {
  const t = {
    neutral: "border-line bg-slate-50 text-ink-2",
    amber: "border-amber-200 bg-amber-50/70 text-amber-900",
    brand: "border-brand-100 bg-brand-50/70 text-ink",
    red: "border-rose-200 bg-rose-50/70 text-rose-900",
    green: "border-emerald-200 bg-emerald-50/70 text-emerald-900",
  }[tone];
  return (
    <div className={cx("flex items-start gap-3 rounded-xl border px-4 py-3 text-[13px]", t)}>
      {icon && <div className="mt-0.5 shrink-0">{icon}</div>}
      <div className="min-w-0 flex-1">
        {title && <div className="font-semibold">{title}</div>}
        {children && <div className={cx(title ? "mt-0.5" : "", "opacity-90")}>{children}</div>}
      </div>
      {action && <div className="shrink-0 self-center">{action}</div>}
    </div>
  );
}

export function AirlineMark({ code }: { code: string }) {
  const colors: Record<string, string> = {
    "6E": "bg-[#1e1b8a] text-white",
    QP: "bg-[#ff6a00] text-white",
    IX: "bg-[#d6203d] text-white",
    AI: "bg-[#b3121a] text-white",
    UK: "bg-[#5b2a86] text-white",
    SG: "bg-[#d32f2f] text-white",
  };
  return (
    <span className={cx("grid h-8 w-8 shrink-0 place-items-center rounded-lg text-[11px] font-bold tracking-tight", colors[code] ?? "bg-slate-800 text-white")}>
      {code}
    </span>
  );
}
