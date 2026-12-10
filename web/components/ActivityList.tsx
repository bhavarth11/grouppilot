"use client";

import Link from "next/link";
import { Bot, CircleCheck, CircleX, ShieldCheck, Sparkles, User } from "lucide-react";
import type { Activity, TripCard } from "@/lib/api";
import { ago, tidy } from "@/lib/format";
import { cx } from "@/components/ui";

function icon(a: Activity) {
  if (!a.ok) return { I: CircleX, c: "bg-rose-50 text-rose-600" };
  if (a.action.startsWith("change.approved") || a.action.startsWith("change.executed")) return { I: CircleCheck, c: "bg-emerald-50 text-emerald-600" };
  if (a.actor === "copilot") return { I: Sparkles, c: "bg-brand-50 text-brand" };
  if (a.actor === "agent") return { I: User, c: "bg-slate-100 text-slate-600" };
  if (a.actor === "bot") return { I: Bot, c: "bg-violet-50 text-violet-600" };
  return { I: ShieldCheck, c: "bg-slate-100 text-slate-600" };
}

export function ActivityList({ items, trips, dense }: { items: Activity[]; trips?: TripCard[]; dense?: boolean }) {
  if (!items.length) return <div className="py-6 text-center text-[12.5px] text-muted">Nothing yet.</div>;
  const name = (id: string | null) => trips?.find((t) => t.trip_id === id)?.name.split(",")[0];
  return (
    <ol className="relative">
      {items.map((a, i) => {
        const { I, c } = icon(a);
        return (
          <li key={i} className={cx("relative flex gap-3", dense ? "py-1.5" : "py-2")}>
            {i < items.length - 1 && <span className="absolute left-[13px] top-8 h-[calc(100%-20px)] w-px bg-line" />}
            <span className={cx("relative z-10 grid h-[27px] w-[27px] shrink-0 place-items-center rounded-full ring-4 ring-white", c)}>
              <I className="h-3.5 w-3.5" />
            </span>
            <div className="min-w-0 flex-1 pt-0.5">
              <div className="flex items-baseline gap-2">
                <span className="text-[12.5px] font-medium text-ink">{a.label}</span>
                <span className="ml-auto shrink-0 text-[11px] text-faint">{ago(a.at)}</span>
              </div>
              {a.text && <div className="mt-0.5 line-clamp-2 text-[12px] leading-snug text-muted">{tidy(a.text)}</div>}
              {trips && a.trip_id && (
                <Link href={`/trips/${a.trip_id}`} className="text-[11.5px] text-faint hover:text-brand">
                  {name(a.trip_id)}
                </Link>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
