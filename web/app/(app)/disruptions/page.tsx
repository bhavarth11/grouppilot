"use client";

import Link from "next/link";
import { Radar, TriangleAlert } from "lucide-react";
import { useData } from "@/lib/store";
import { day } from "@/lib/format";
import { ButtonLink, Card, CardHeader, Empty, PageHeader, Skeleton } from "@/components/ui";

export default function DisruptionsPage() {
  const { overview } = useData();
  const hits = overview?.trips.flatMap((t) => t.disruptions.map((d) => ({ ...d, trip: t })) ) ?? [];
  return (
    <div className="mx-auto max-w-[1360px] px-6 py-7">
      <PageHeader title="Disruptions" sub="Booked flights the airline has cancelled, as TBO reports them." />
      {!overview ? <Skeleton className="h-32" /> : hits.length === 0 ? (
        <Empty
          icon={<Radar className="h-5 w-5" />}
          title={overview.kpis.watched_pnrs ? `All clear on ${overview.kpis.watched_pnrs} booked PNRs` : "Nothing booked to watch yet"}
          body={overview.kpis.watched_pnrs ? "GroupPilot checks each booking with TBO. A cancellation shows up here with the travellers affected." : "Book a trip first, then use the demo control “Cancel 6E 2134” to see a disruption."}
        />
      ) : (
        <div className="space-y-4">
          {hits.map((d) => (
            <Card key={d.booking_id} className="overflow-hidden">
              <CardHeader
                icon={<TriangleAlert className="h-4 w-4 text-rose-600" />}
                title={`${d.flight} ${d.route} on ${day(d.date)} cancelled by the airline`}
                sub={`${d.trip.name} · PNR ${d.pnr} · ${d.travellers} travellers`}
                right={<ButtonLink variant="danger" href={`/trips/${d.trip.trip_id}`}>Fix it with the copilot</ButtonLink>}
              />
              <div className="grid grid-cols-3 gap-4 px-5 py-4 text-[12.5px]">
                <div><div className="text-muted">What TBO says</div><div className="mt-0.5 font-medium">Airline cancelled · full refund due</div></div>
                <div><div className="text-muted">What stays</div><div className="mt-0.5 font-medium">Hotel nights and transfers</div></div>
                <div><div className="text-muted">What happens next</div><div className="mt-0.5 font-medium">Copilot proposes a rebooking for approval</div></div>
              </div>
            </Card>
          ))}
        </div>
      )}
      <p className="mt-4 text-[12px] text-muted">Rebookings you approve appear in <Link className="text-brand hover:underline" href="/bookings">Bookings</Link>.</p>
    </div>
  );
}
