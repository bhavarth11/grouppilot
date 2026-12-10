"use client";

import { useEffect, useState } from "react";
import { api, type GuestLink } from "@/lib/api";
import { useData } from "@/lib/store";
import { PaymentsPanel } from "@/components/trip/TripTabs";
import { Empty, PageHeader, Skeleton } from "@/components/ui";

export default function PaymentsPage() {
  const { overview } = useData();
  const [links, setLinks] = useState<Record<string, GuestLink[]> | null>(null);
  useEffect(() => {
    if (!overview) return;
    Promise.all(overview.trips.map((t) => api<GuestLink[]>(`/trips/${t.trip_id}/guest-links`).then((l) => [t.trip_id, l] as const)))
      .then((pairs) => setLinks(Object.fromEntries(pairs)));
  }, [overview]);
  return (
    <div className="mx-auto max-w-[1360px] px-6 py-7">
      <PageHeader title="Guest payments" sub="Each payer's private link: what they owe, what they've paid. Payments are simulated in this demo." />
      {!links || !overview ? <Skeleton className="h-48" /> : (
        <div className="space-y-6">
          {[...overview.trips].sort((a, b) => Number(!!b.quote_total_paise) - Number(!!a.quote_total_paise)).map((t) => (
            <div key={t.trip_id}>
              <div className="mb-2 text-[13px] font-semibold">{t.name}</div>
              {links[t.trip_id]?.length ? <PaymentsPanel links={links[t.trip_id]} /> : <Empty title="No links yet" body="Links appear once the trip has a quote." />}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
