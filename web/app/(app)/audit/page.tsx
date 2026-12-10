"use client";

import { useEffect, useState } from "react";
import { api, type Activity } from "@/lib/api";
import { useData } from "@/lib/store";
import { Badge, Card, PageHeader, Skeleton } from "@/components/ui";

export default function AuditPage() {
  const { overview } = useData();
  const [rows, setRows] = useState<Activity[] | null>(null);
  useEffect(() => { api<Activity[]>("/views/activity?limit=300").then(setRows); }, [overview]);
  const trip = (id: string | null) => overview?.trips.find((t) => t.trip_id === id)?.name.split(",")[0] ?? "—";
  return (
    <div className="mx-auto max-w-[1360px] px-6 py-7">
      <PageHeader title="Audit log" sub="Append-only record of every copilot step, proposal, approval and execution, with who did it." />
      {!rows ? <Skeleton className="h-64" /> : (
        <Card>
          <table className="w-full text-left text-[12.5px]">
            <thead>
              <tr className="border-b border-line-2 text-[11px] uppercase tracking-wider text-faint">
                <th className="px-5 py-2.5 font-medium">Time (UTC)</th>
                <th className="px-3 py-2.5 font-medium">Actor</th>
                <th className="px-3 py-2.5 font-medium">Event</th>
                <th className="px-3 py-2.5 font-medium">Detail</th>
                <th className="px-5 py-2.5 font-medium">Trip</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((a, i) => (
                <tr key={i} className="border-b border-line-2 last:border-0 hover:bg-slate-50/70">
                  <td className="tnum whitespace-nowrap px-5 py-2 font-mono text-[11.5px] text-muted">{a.at.replace("T", " ").slice(0, 19)}</td>
                  <td className="px-3 py-2"><Badge tone={a.actor === "copilot" ? "brand" : a.actor === "agent" ? "neutral" : "violet"}>{a.actor}</Badge></td>
                  <td className="px-3 py-2 font-medium">{a.label}</td>
                  <td className="max-w-[520px] truncate px-3 py-2 text-ink-2">{a.text ?? (a.change_id ? <span className="font-mono text-[11.5px]">{a.change_id}</span> : "—")}</td>
                  <td className="px-5 py-2 text-muted">{trip(a.trip_id)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
