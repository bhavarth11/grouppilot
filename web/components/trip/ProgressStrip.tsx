"use client";

import { Check, TriangleAlert } from "lucide-react";
import type { Stage } from "@/lib/api";
import { cx } from "@/components/ui";

const STEPS = [
  { id: "brief", label: "Brief", sub: "Read into a trip" },
  { id: "quoted", label: "Plan and quote", sub: "Priced on TBO" },
  { id: "approve", label: "Approve", sub: "One signed change" },
  { id: "booked", label: "Book", sub: "Safe, step by step" },
  { id: "watch", label: "Change", sub: "Plans and disruptions" },
] as const;

/** Where this trip is, and what comes next. */
export function ProgressStrip({ stage, executing }: { stage: Stage; executing?: boolean }) {
  const at = { brief: 1, quoted: 2, approve: 2, booked: 4, disrupted: 4, cancelled: 5 }[stage] + (executing ? 1 : 0);
  return (
    <ol className="flex items-stretch rounded-xl border border-line bg-white p-1.5 shadow-card">
      {STEPS.map((s, i) => {
        const done = i < at || (stage === "booked" && i === 3);
        const current = !done && i === at;
        const alert = stage === "disrupted" && s.id === "watch";
        return (
          <li key={s.id} className={cx("relative flex flex-1 items-center gap-2.5 rounded-lg px-3 py-2", current && "bg-brand-50/70", alert && "bg-rose-50")}>
            <span
              className={cx(
                "grid h-6 w-6 shrink-0 place-items-center rounded-full text-[11px] font-semibold",
                alert ? "bg-rose-500 text-white" : done ? "bg-emerald-500 text-white" : current ? "bg-brand text-white ring-4 ring-brand-100" : "bg-slate-100 text-slate-500",
              )}
            >
              {alert ? <TriangleAlert className="h-3 w-3" /> : done ? <Check className="h-3.5 w-3.5" strokeWidth={3} /> : i + 1}
            </span>
            <span className="min-w-0">
              <span className={cx("block truncate text-[12.5px] font-semibold", done || current || alert ? "text-ink" : "text-muted")}>{s.label}</span>
              <span className="block truncate text-[11px] text-muted">{alert ? "A flight was cancelled" : s.sub}</span>
            </span>
            {i < STEPS.length - 1 && <span className={cx("ml-auto hidden h-px w-6 shrink-0 xl:block", done ? "bg-emerald-300" : "bg-line")} />}
          </li>
        );
      })}
    </ol>
  );
}
