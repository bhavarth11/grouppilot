"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ArrowRight, BadgeCheck, CalendarCheck2, Check, IndianRupee, Loader2, PlayCircle, Radar, ShieldCheck, TriangleAlert, Users } from "lucide-react";
import { useData } from "@/lib/store";
import { type Stage, type TripCard } from "@/lib/api";
import { inr, inrShort } from "@/lib/format";
import { TripTable } from "@/components/TripTable";
import { ActivityList } from "@/components/ActivityList";
import { WHAT_IFS } from "@/components/tour/steps";
import { Badge, ButtonLink, Card, CardHeader, cx, Empty, PageHeader, Skeleton, Stat } from "@/components/ui";

export default function Overview() {
  const { overview } = useData();
  const router = useRouter();
  const k = overview?.kpis;
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";

  return (
    <div className="mx-auto max-w-[1360px] px-6 py-7">
      <PageHeader
        title={`${greet}, Farah`}
        sub={
          overview ? (
            <>
              {k!.trips} group trips open
              {k!.awaiting_count > 0 && <> · <span className="font-medium text-amber-700">{k!.awaiting_count} waiting for your approval</span></>}
              {k!.disruptions > 0 && <> · <span className="font-medium text-rose-700">{k!.disruptions} flight cancelled by an airline</span></>}
            </>
          ) : (
            "Loading your desk…"
          )
        }
      />

      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        {k ? (
          <>
            <Stat label="Travellers on open trips" value={k.travellers} sub={`${k.trips} trips · ${new Set(overview!.trips.flatMap((t) => t.origins.map((o) => o.code))).size} origin cities`} icon={<Users className="h-4 w-4" />} accent="bg-indigo-50 text-indigo-600" />
            <Stat label="Quoted from TBO fares" value={inrShort(k.quoted_paise)} sub={`${overview!.trips.filter((t) => t.quote_total_paise).length} of ${k.trips} trips priced`} icon={<IndianRupee className="h-4 w-4" />} accent="bg-sky-50 text-sky-600" />
            <Stat label="Waiting for approval" value={inrShort(k.awaiting_paise)} sub={k.awaiting_count ? `${k.awaiting_count} change${k.awaiting_count > 1 ? "s" : ""} · nothing booked yet` : "Nothing waiting"} icon={<BadgeCheck className="h-4 w-4" />} accent="bg-amber-50 text-amber-600" />
            <Stat label="Booked through TBO" value={inrShort(k.booked_paise)} sub={k.watched_pnrs ? `Watching ${k.watched_pnrs} PNRs for disruptions` : "No bookings yet"} icon={<CalendarCheck2 className="h-4 w-4" />} accent="bg-emerald-50 text-emerald-600" />
          </>
        ) : (
          [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[112px] rounded-xl" />)
        )}
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
        <Pipeline trips={overview?.trips ?? null} />
        <NeedsYou />
      </div>

      <Card className="mt-6">
        <CardHeader title="Group trips" sub="Every open trip, its stage and what it needs next" right={<ButtonLink href="/trips" className="h-7 text-[12.5px]">View all</ButtonLink>} />
        {!overview ? (
          <div className="space-y-3 p-5">{[0, 1].map((i) => <Skeleton key={i} className="h-14" />)}</div>
        ) : overview.trips.length === 0 ? (
          <div className="p-5"><Empty title="No trips yet" body="Briefs that arrive by email show up here." /></div>
        ) : (
          <TripTable trips={overview.trips} onOpen={(id) => router.push(`/trips/${id}`)} />
        )}
      </Card>

      <div className="mt-6 grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader title="Activity" sub="What the copilot and the team did, newest first" right={<Link href="/audit" className="whitespace-nowrap text-[12.5px] font-medium text-brand hover:underline">Audit log</Link>} />
          <div className="px-5 py-3">
            {overview ? <ActivityList items={overview.activity.slice(0, 6)} trips={overview.trips} /> : <Skeleton className="h-40" />}
          </div>
        </Card>
        <Guarantees />
      </div>
    </div>
  );
}

const PROMISES: { title: string; body: string; whatIf?: string }[] = [
  { title: "One approval signs the exact plan", body: "The approval is bound to the diff, the total and the trip version. Change any of them and it has to be approved again." },
  { title: "Undo-able steps first, final ones last", body: "Holds and fare re-checks run before any ticket is issued, so most failures cost nothing." },
  { title: "If TBO fails halfway, everything is undone", body: "Every step already done is reversed in order, and nobody is charged.", whatIf: "rollback" },
  { title: "A timeout never books twice", body: "When TBO takes a booking but the reply is lost, GroupPilot asks TBO before retrying.", whatIf: "timeout" },
  { title: "Cancelled flights are caught and rebooked", body: "Booked PNRs are watched on TBO. The copilot proposes a rebooking that still makes the cut-off.", whatIf: "disruption" },
];

function Guarantees() {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  return (
    <Card>
      <CardHeader title="What keeps a booking safe" sub="Built into every booking. Try the hard cases live." right={<Badge tone="green"><ShieldCheck className="h-3 w-3" /> Safe write layer</Badge>} />
      <ul className="divide-y divide-line-2">
        {PROMISES.map((p) => {
          const w = WHAT_IFS.find((x) => x.id === p.whatIf);
          return (
            <li key={p.title} className="flex items-start gap-3 px-5 py-3">
              <span className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-emerald-600"><Check className="h-3.5 w-3.5" /></span>
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-medium text-ink">{p.title}</div>
                <div className="text-[12px] leading-snug text-muted">{p.body}</div>
              </div>
              {w && (
                <button
                  disabled={!!busy}
                  onClick={async () => {
                    setBusy(w.id);
                    try {
                      router.push(await w.run());
                    } finally {
                      setBusy(null);
                    }
                  }}
                  className="mt-0.5 inline-flex shrink-0 items-center gap-1 rounded-md border border-line px-2 py-1 text-[12px] font-medium text-brand shadow-card hover:bg-brand-50 disabled:opacity-60"
                >
                  {busy === w.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <PlayCircle className="h-3 w-3" />} Show me
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

const STAGES: { id: Stage; label: string; color: string }[] = [
  { id: "brief", label: "New brief", color: "bg-slate-400" },
  { id: "quoted", label: "Quoted", color: "bg-sky-500" },
  { id: "approve", label: "Needs approval", color: "bg-amber-500" },
  { id: "booked", label: "Booked", color: "bg-emerald-500" },
  { id: "disrupted", label: "Disrupted", color: "bg-rose-500" },
];

function Pipeline({ trips }: { trips: TripCard[] | null }) {
  return (
    <Card className="flex flex-col px-5 py-4">
      <div className="flex items-center justify-between">
        <div className="text-[13.5px] font-semibold">Pipeline</div>
        <div className="text-[12px] text-muted">Trips by stage, travellers in each</div>
      </div>
      <div className="mt-3 grid flex-1 grid-cols-5 gap-2">
        {STAGES.map((s, i) => {
          const here = trips?.filter((t) => t.stage === s.id) ?? [];
          const pax = here.reduce((a, t) => a + t.travellers, 0);
          return (
            <div key={s.id} className={cx("relative rounded-lg border px-3 py-2.5", here.length ? "border-line bg-white" : "border-dashed border-line bg-slate-50/60")}>
              <div className="flex items-center gap-1.5 text-[12px] font-medium text-ink-2">
                <span className={cx("h-2 w-2 rounded-full", s.color)} />
                {s.label}
              </div>
              <div className="tnum mt-1 text-[20px] font-semibold tracking-tight">{trips ? here.length : "–"}</div>
              <div className="text-[11.5px] text-muted">{pax ? `${pax} travellers` : "—"}</div>
              {i < STAGES.length - 1 && <ArrowRight className="absolute -right-[13px] top-1/2 z-10 h-3.5 w-3.5 -translate-y-1/2 rounded-full bg-white text-faint" />}
            </div>
          );
        })}
      </div>
    </Card>
  );
}

function NeedsYou() {
  const { overview } = useData();
  const approvals = overview?.approvals ?? [];
  const disrupted = overview?.trips.filter((t) => t.disruptions.length) ?? [];
  const n = approvals.length + disrupted.length;
  return (
    <Card>
      <CardHeader title="Needs you" sub={n ? `${n} item${n > 1 ? "s" : ""}` : "You're all caught up"} right={n ? <Badge tone="amber">{n}</Badge> : null} />
      <div className="divide-y divide-line-2">
        {disrupted.map((t) =>
          t.disruptions.map((d) => (
            <Link key={d.booking_id} href={`/trips/${t.trip_id}`} className="flex items-start gap-3 px-5 py-3.5 hover:bg-slate-50">
              <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-rose-50 text-rose-600"><TriangleAlert className="h-3.5 w-3.5" /></span>
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-medium">{d.flight} cancelled by the airline</div>
                <div className="text-[12px] text-muted">{t.name} · {d.travellers} travellers · PNR {d.pnr}</div>
              </div>
            </Link>
          )),
        )}
        {approvals.map((a) => (
          <Link key={a.change_id} href={`/trips/${a.trip_id}?change=${a.change_id}`} className="flex items-start gap-3 px-5 py-3.5 hover:bg-slate-50">
            <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-amber-50 text-amber-600"><BadgeCheck className="h-3.5 w-3.5" /></span>
            <div className="min-w-0 flex-1">
              <div className="text-[13px] font-medium">{a.kind.includes("rebook") ? "Rebooking" : "Booking"} ready for approval</div>
              <div className="truncate text-[12px] text-muted">{a.trip}</div>
            </div>
            <div className="tnum text-right text-[13px] font-semibold">{inr(a.total_charge_paise)}</div>
          </Link>
        ))}
        {n === 0 && (
          <div className="flex items-center gap-3 px-5 py-5 text-[12.5px] text-muted">
            <Radar className="h-4 w-4 text-emerald-500" />
            {overview?.kpis.watched_pnrs ? `Watching ${overview.kpis.watched_pnrs} booked PNRs on TBO for cancellations.` : "Approvals and airline disruptions will land here."}
          </div>
        )}
      </div>
    </Card>
  );
}

