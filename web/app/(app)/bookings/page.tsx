"use client";

import Link from "next/link";
import { CalendarCheck2 } from "lucide-react";
import { useData } from "@/lib/store";
import { ago, inr } from "@/lib/format";
import { Badge, Card, Empty, PageHeader, Skeleton } from "@/components/ui";

const TONE: Record<string, "green" | "amber" | "red" | "neutral" | "blue"> = { done: "green", proposed: "amber", approved: "blue", executing: "blue", rolled_back: "red", failed: "red", expired: "neutral", superseded: "neutral" };

export default function BookingsPage() {
  const { overview } = useData();
  const rows = overview?.trips.flatMap((t) => t.changes.map((c) => ({ ...c, trip: t.name, trip_id: t.trip_id }))) ?? [];
  return (
    <div className="mx-auto max-w-[1360px] px-6 py-7">
      <PageHeader title="Bookings" sub="Every change across trips: what was proposed, approved, booked on TBO, or rolled back." />
      {!overview ? <Skeleton className="h-32" /> : rows.length === 0 ? (
        <Empty icon={<CalendarCheck2 className="h-5 w-5" />} title="No bookings yet" body="Plan a trip and approve its booking to see it here." />
      ) : (
        <Card>
          <table className="w-full text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-2 text-[11.5px] uppercase tracking-wider text-faint">
                <th className="px-5 py-2.5 font-medium">Change</th>
                <th className="px-3 py-2.5 font-medium">Trip</th>
                <th className="px-3 py-2.5 font-medium">Status</th>
                <th className="px-3 py-2.5 text-right font-medium">Steps</th>
                <th className="px-3 py-2.5 text-right font-medium">Amount</th>
                <th className="px-5 py-2.5 text-right font-medium">Updated</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.change_id} className="border-b border-line-2 last:border-0 hover:bg-slate-50/70">
                  <td className="px-5 py-3">
                    <Link href={`/trips/${c.trip_id}?change=${c.change_id}`} className="font-medium hover:text-brand">{c.kind.includes("rebook") ? "Rebooking" : "Booking"}</Link>
                    <div className="font-mono text-[11.5px] text-muted">{c.change_id}</div>
                  </td>
                  <td className="px-3 py-3 text-ink-2">{c.trip}</td>
                  <td className="px-3 py-3"><Badge tone={TONE[c.status] ?? "neutral"} dot>{c.status.replace("_", " ")}</Badge></td>
                  <td className="tnum px-3 py-3 text-right">{c.steps}</td>
                  <td className="tnum px-3 py-3 text-right font-medium">{inr(c.total_charge_paise)}</td>
                  <td className="px-5 py-3 text-right text-muted">{ago(c.at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
