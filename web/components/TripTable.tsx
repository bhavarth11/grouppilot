"use client";

import { ArrowRight } from "lucide-react";
import type { TripCard } from "@/lib/api";
import { dateRange, inr, KIND_LABEL, nights } from "@/lib/format";
import { cx, Meter, StagePill } from "@/components/ui";

export function TripTable({ trips, onOpen }: { trips: TripCard[]; onOpen: (id: string) => void }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-[13px]">
        <thead>
          <tr className="border-b border-line-2 text-[11.5px] font-medium uppercase tracking-wider text-faint">
            <th className="px-5 py-2.5 font-medium">Trip</th>
            <th className="px-3 py-2.5 font-medium">Stage</th>
            <th className="hidden px-3 py-2.5 font-medium 2xl:table-cell">Dates</th>
            <th className="px-3 py-2.5 font-medium">Travellers</th>
            <th className="px-5 py-2.5 text-right font-medium">Value</th>
          </tr>
        </thead>
        <tbody>
          {trips.map((t) => {
            const budget = t.budget_per_head_paise;
            return (
              <tr key={t.trip_id} data-tour={`trip-row-${t.trip_id}`} onClick={() => onOpen(t.trip_id)} className="group cursor-pointer border-b border-line-2 last:border-0 hover:bg-slate-50/80">
                <td className="px-5 py-3.5">
                  <div className="flex items-center gap-3">
                    <span className={cx("grid h-9 w-9 shrink-0 place-items-center rounded-lg text-[11px] font-bold", t.kind === "wedding" ? "bg-rose-50 text-rose-600" : "bg-indigo-50 text-indigo-600")}>
                      {t.destination}
                    </span>
                    <div className="min-w-0">
                      <div className="truncate font-medium text-ink group-hover:text-brand">{t.name}</div>
                      <div className="truncate text-[12px] text-muted">{KIND_LABEL[t.kind] ?? t.kind} · {t.agency}</div>
                      <div className="text-[12px] text-muted 2xl:hidden">{dateRange(t.start_date, t.end_date)} · {t.destination_name}</div>
                    </div>
                  </div>
                </td>
                <td className="whitespace-nowrap px-3 py-3.5">
                  <StagePill stage={t.stage} />
                  <div className={cx("mt-1 flex items-center gap-1 text-[12px] font-medium", t.stage === "approve" ? "text-amber-700" : t.stage === "disrupted" ? "text-rose-700" : "text-brand")}>
                    {t.next_step} <ArrowRight className="h-3 w-3 transition-transform group-hover:translate-x-0.5" />
                  </div>
                </td>
                <td className="hidden whitespace-nowrap px-3 py-3.5 2xl:table-cell">
                  <div>{dateRange(t.start_date, t.end_date)}</div>
                  <div className="text-[12px] text-muted">{nights(t.start_date, t.end_date)} nights · {t.destination_name}</div>
                </td>
                <td className="px-3 py-3.5">
                  <div className="tnum font-medium">{t.travellers}</div>
                  <div className="mt-0.5 flex gap-1 whitespace-nowrap text-[11.5px] text-muted">
                    {t.origins.map((o) => (
                      <span key={o.code} className="rounded bg-slate-100 px-1 text-slate-600">{o.code} {o.count}</span>
                    ))}
                  </div>
                </td>
                <td className="whitespace-nowrap px-5 py-3.5 text-right">
                  {t.quote_total_paise ? (
                    <>
                      <div className="tnum font-medium">{inr(t.quote_total_paise)}</div>
                      <div className="tnum text-[12px] text-muted">{inr(t.per_head_paise)} / head</div>
                      {budget && t.per_head_paise ? <Meter value={t.per_head_paise} max={budget} tone={t.per_head_paise > budget ? "red" : "green"} className="ml-auto mt-1 w-24" /> : null}
                    </>
                  ) : (
                    <span className="text-muted">Not priced</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

