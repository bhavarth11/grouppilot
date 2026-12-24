"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useData } from "@/lib/store";
import type { Stage } from "@/lib/api";
import { TripTable } from "@/components/TripTable";
import { Card, cx, PageHeader, Skeleton } from "@/components/ui";

const FILTERS: { id: Stage | "all"; label: string }[] = [
  { id: "all", label: "All" },
  { id: "brief", label: "New brief" },
  { id: "quoted", label: "Quoted" },
  { id: "approve", label: "Needs approval" },
  { id: "booked", label: "Booked" },
  { id: "disrupted", label: "Disrupted" },
  { id: "cancelled", label: "Cancelled" },
];

export default function TripsPage() {
  const { overview } = useData();
  const router = useRouter();
  const [f, setF] = useState<Stage | "all">("all");
  const trips = overview?.trips.filter((t) => f === "all" || t.stage === f) ?? [];
  return (
    <div className="mx-auto max-w-[1360px] px-6 py-7">
      <PageHeader title="Trips" sub="Every group trip on the desk. Click one to open its workspace." />
      <div className="mb-3 flex gap-1.5">
        {FILTERS.map((x) => {
          const n = x.id === "all" ? overview?.trips.length : overview?.trips.filter((t) => t.stage === x.id).length;
          return (
            <button key={x.id} onClick={() => setF(x.id)} className={cx("flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[12.5px] font-medium ring-1 ring-inset", f === x.id ? "bg-ink text-white ring-ink" : "bg-white text-ink-2 ring-line hover:bg-slate-50")}>
              {x.label}
              <span className={cx("tnum rounded px-1 text-[11px]", f === x.id ? "bg-white/20" : "bg-slate-100 text-slate-500")}>{n ?? "–"}</span>
            </button>
          );
        })}
      </div>
      <Card>{overview ? <TripTable trips={trips} onOpen={(id) => router.push(`/trips/${id}`)} /> : <Skeleton className="m-5 h-24" />}</Card>
    </div>
  );
}
