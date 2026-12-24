"use client";

import { BedDouble, Bus, Clock3, Mail, MapPin, Plane, PlaneLanding, PlaneTakeoff, Sparkles, Ticket, Utensils } from "lucide-react";
import type { FlightOpt, Plan, TripDetail } from "@/lib/api";
import { day, hm, inr, minutesBetween, time } from "@/lib/format";
import { AiChip, AirlineMark, Badge, Button, Card, CardHeader, cx, Empty, Meter, RuleChip } from "@/components/ui";

const PAYER_COLORS = ["bg-indigo-500", "bg-sky-400", "bg-amber-400", "bg-emerald-400", "bg-rose-400", "bg-violet-400", "bg-slate-400"];

export function BriefCard({ trip, onPlan, busy }: { trip: TripDetail; onPlan?: () => void; busy?: boolean }) {
  const from = trip.kind === "wedding" ? "Rakesh Sharma, father of the bride" : "Anjali Desai, HR, Zenith Pharma";
  return (
    <Card data-tour="brief" className="overflow-hidden">
      <div className="flex items-center gap-3 border-b border-line-2 bg-slate-50/70 px-5 py-3">
        <span className="grid h-8 w-8 place-items-center rounded-full bg-white text-slate-500 ring-1 ring-line"><Mail className="h-4 w-4" /></span>
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-semibold">{from}</div>
          <div className="text-[12px] text-muted">to groups@coastline.travel · Brief for {trip.name}</div>
        </div>
        <Badge tone="neutral">Email</Badge>
      </div>
      <div className="px-5 py-4">
        <p className="whitespace-pre-line text-[14px] leading-relaxed text-ink-2">{trip.brief}</p>
        <div className="mt-4 flex flex-wrap gap-2 border-t border-line-2 pt-4 text-[12px]">
          <span className="text-muted">Read into the trip:</span>
          <Badge tone="brand">{trip.travellers} travellers</Badge>
          {Object.entries(trip.by_origin).map(([o, n]) => (
            <Badge key={o} tone="neutral">{n} from {o}</Badge>
          ))}
          {trip.must_arrive_by && <Badge tone="amber">Land by {time(trip.must_arrive_by)} on {day(trip.must_arrive_by)}</Badge>}
          {trip.sponsor && <Badge tone="violet">Sponsor: {trip.sponsor}</Badge>}
        </div>
        {onPlan && (
          <div className="mt-4 flex items-center gap-3 rounded-lg bg-brand-50/60 px-4 py-3 ring-1 ring-inset ring-brand-100">
            <Sparkles className="h-4 w-4 text-brand" />
            <span className="flex-1 text-[13px] text-ink-2">The copilot can plan and price this from TBO&apos;s live inventory in about a minute.</span>
            <Button variant="primary" size="sm" onClick={onPlan} disabled={busy}>Plan from the brief</Button>
          </div>
        )}
      </div>
    </Card>
  );
}

export function PlanView({ plan, trip }: { plan: Plan; trip: TripDetail }) {
  const q = plan.quote;
  if (!q) return <Empty title="No plan yet" body="Ask the copilot to plan this trip from the brief." />;
  const budget = plan.trip.budget_per_head_paise;
  const under = budget ? budget - q.per_head_paise : null;
  const payerTotal = q.by_payer.reduce((a, p) => a + p.amount_paise, 0);

  return (
    <div className="space-y-5">
      <Card data-tour="plan-summary" className="p-5">
        <div className="flex flex-wrap items-start gap-x-10 gap-y-4">
          <div>
            <div className="text-[12px] font-medium text-muted">Quote total</div>
            <div className="tnum mt-0.5 text-[30px] font-semibold leading-tight tracking-tight">{inr(q.total_paise)}</div>
            <div className="text-[12px] text-muted">
              {plan.trip.travellers} travellers · {q.markup_pct}% agency markup included
            </div>
          </div>
          <div className="min-w-[220px] flex-1">
            <div className="flex items-baseline justify-between text-[12px] font-medium text-muted">
              <span>Per head</span>
              {budget && <span>Budget {inr(budget)}</span>}
            </div>
            <div className="tnum mt-0.5 text-[22px] font-semibold tracking-tight">{inr(q.per_head_paise)}</div>
            {budget && (
              <>
                <Meter value={q.per_head_paise} max={budget} tone={under! < 0 ? "red" : "green"} className="mt-2 h-2" />
                <div className={cx("mt-1.5 text-[12px] font-medium", under! < 0 ? "text-rose-700" : "text-emerald-700")}>
                  {under! >= 0 ? `${inr(under)} a head under budget` : `${inr(-under!)} a head over budget`}
                </div>
              </>
            )}
          </div>
          <div className="grid grid-cols-3 gap-6 text-[12px]">
            <Mini label="Flights searched" value={plan.considered.air} />
            <Mini label="Hotel rates" value={plan.considered.hotel} />
            <Mini label="Transfer quotes" value={plan.considered.transfer} />
          </div>
        </div>
        {q.warnings.length > 0 && (
          <div className="mt-4 space-y-2 border-t border-line-2 pt-4">
            {q.warnings.map((w, i) => (
              <div key={i} className="flex items-start gap-2.5 text-[12.5px] leading-snug text-ink-2">
                <RuleChip>{w.includes("9 travellers") ? "TBO limit" : "Rule"}</RuleChip>
                <span>{w}</span>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card>
        <CardHeader
          icon={<Plane className="h-4 w-4" />}
          title="Flights"
          sub={`${plan.groups.length} groups by home city · every one lands before ${time(trip.must_arrive_by)}`}
          right={<AiChip>Copilot&apos;s pick</AiChip>}
        />
        <div className="divide-y divide-line-2">
          {plan.groups.map((g) => (
            <div key={g.origin} className="px-5 py-4">
              <div className="mb-3 flex items-center gap-2">
                <span className="text-[13.5px] font-semibold">{g.city}</span>
                <Badge tone="neutral">{g.count} travellers</Badge>
                <span className="tnum ml-auto text-[13px] font-medium">{inr(g.amount_paise)}</span>
              </div>
              <div className="grid gap-2.5 lg:grid-cols-2">
                {g.outbound && <FlightRow f={g.outbound} dir="out" mustArrive={trip.must_arrive_by} />}
                {g.return && <FlightRow f={g.return} dir="back" />}
              </div>
            </div>
          ))}
        </div>
      </Card>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        {plan.hotels.map((h) => (
          <Card key={h.option_id} className="overflow-hidden">
            <div className="relative h-24 bg-gradient-to-br from-sky-100 via-cyan-50 to-emerald-50">
              <div className="absolute inset-0 opacity-60 [background-image:radial-gradient(circle_at_20%_120%,#7dd3fc_0,transparent_50%),radial-gradient(circle_at_90%_-20%,#a7f3d0_0,transparent_45%)]" />
              <div className="absolute bottom-3 left-5 flex items-center gap-2">
                <span className="grid h-9 w-9 place-items-center rounded-lg bg-white/90 text-sky-700 shadow-card"><BedDouble className="h-4.5 w-4.5" /></span>
                <div>
                  <div className="text-[14.5px] font-semibold leading-tight">{h.hotel_name}</div>
                  <div className="flex items-center gap-1 text-[12px] text-ink-2"><MapPin className="h-3 w-3" />{h.area} · {"★".repeat(h.stars)}</div>
                </div>
              </div>
              <div className="absolute right-4 top-3"><AiChip>Copilot&apos;s pick</AiChip></div>
            </div>
            <div className="grid grid-cols-2 gap-x-6 gap-y-3 px-5 py-4 text-[12.5px]">
              <Fact label="Rooms" value={`${h.rooms} × ${h.room_name}`} />
              <Fact label="Nights" value={`${h.nights} · ${day(trip.start_date)} to ${day(trip.end_date)}`} />
              <Fact label="Meals" value={<span className="inline-flex items-center gap-1"><Utensils className="h-3 w-3" />{h.meal ?? "Room only"}</span>} />
              <Fact label="Cancellation" value={h.refundable && h.cancel_by ? <span className="text-emerald-700">Free until {day(h.cancel_by)}</span> : <span className="text-rose-700">Non-refundable</span>} />
              {h.notes && <div className="col-span-2 rounded-lg bg-slate-50 px-3 py-2 text-ink-2">{h.notes}</div>}
            </div>
            <div className="flex items-center justify-between border-t border-line-2 px-5 py-3 text-[12.5px]">
              <span className="text-muted">{inr(h.per_room_night_paise)} a room a night{h.topup_paise ? ` · top-ups ${inr(h.topup_paise)}` : ""}</span>
              <span className="tnum text-[13.5px] font-semibold">{inr(h.amount_paise)}</span>
            </div>
          </Card>
        ))}

        <div className="space-y-5">
          <Card data-tour="payers">
            <CardHeader title="Who pays" sub="Split by the trip's payer rule" />
            <div className="px-5 py-4">
              <div className="flex h-2.5 overflow-hidden rounded-full bg-slate-100">
                {q.by_payer.map((p, i) => (
                  <div key={p.payer_id} className={cx(PAYER_COLORS[i % PAYER_COLORS.length], "h-full")} style={{ width: `${(p.amount_paise / payerTotal) * 100}%` }} />
                ))}
              </div>
              <ul className="mt-3 space-y-2">
                {q.by_payer.map((p, i) => (
                  <li key={p.payer_id} className="flex items-center gap-2.5 text-[13px]">
                    <span className={cx("h-2.5 w-2.5 rounded-sm", PAYER_COLORS[i % PAYER_COLORS.length])} />
                    <span className="flex-1 truncate">{p.payer_name}</span>
                    <span className="tnum text-muted">{Math.round((p.amount_paise / payerTotal) * 100)}%</span>
                    <span className="tnum w-24 text-right font-medium">{inr(p.amount_paise)}</span>
                  </li>
                ))}
              </ul>
            </div>
          </Card>
          <TransfersCard plan={plan} />
          {plan.experiences.length > 0 && <ExperiencesCard plan={plan} />}
        </div>
      </div>
    </div>
  );
}

function TransfersCard({ plan }: { plan: Plan }) {
  const byDay = new Map<string, { counts: Map<string, number>; amount: number }>();
  for (const t of plan.transfers) {
    const d = byDay.get(t.service_date) ?? { counts: new Map<string, number>(), amount: 0 };
    d.counts.set(t.vehicle, (d.counts.get(t.vehicle) ?? 0) + t.vehicles);
    d.amount += t.amount_paise;
    byDay.set(t.service_date, d);
  }
  return (
    <Card>
      <CardHeader icon={<Bus className="h-4 w-4" />} title="Airport transfers" sub="One vehicle set per arriving flight" />
      <ul className="divide-y divide-line-2">
        {[...byDay.entries()].map(([d, v], i) => (
          <li key={d} className="flex items-center gap-3 px-5 py-3 text-[13px]">
            <span className="w-14 text-muted">{day(d)}</span>
            <span className="flex-1">
              {[...v.counts].map(([name, n]) => `${n} × ${name}`).join(" and ")} <span className="text-muted">{i === 0 ? "airport → hotel" : "hotel → airport"}</span>
            </span>
            <span className="tnum font-medium">{inr(v.amount)}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function ExperiencesCard({ plan }: { plan: Plan }) {
  return (
    <Card>
      <CardHeader icon={<Ticket className="h-4 w-4" />} title="Things to do" sub="For the whole group" />
      <ul className="divide-y divide-line-2">
        {plan.experiences.map((e) => (
          <li key={e.option_id} className="flex items-center gap-3 px-5 py-3 text-[13px]">
            <span className="w-14 text-muted">{day(e.service_date)}</span>
            <span className="flex-1">
              {e.name} <span className="text-muted">{e.starts} · {e.travellers} people</span>
            </span>
            <span className="tnum font-medium">{inr(e.amount_paise)}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function FlightRow({ f, dir, mustArrive }: { f: FlightOpt; dir: "out" | "back"; mustArrive?: string | null }) {
  const dur = minutesBetween(f.departs_at, f.arrives_at);
  const spare = dir === "out" && mustArrive ? minutesBetween(f.arrives_at, mustArrive) : null;
  return (
    <div className="rounded-xl border border-line-2 bg-slate-50/50 px-3.5 py-3">
      <div className="flex items-center gap-3">
        <AirlineMark code={f.flight_number.split(" ")[0]} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 text-[12px] text-muted">
            {dir === "out" ? <PlaneTakeoff className="h-3 w-3" /> : <PlaneLanding className="h-3 w-3" />}
            {dir === "out" ? "Out" : "Back"} · {day(f.departs_at, { weekday: "short", day: "numeric", month: "short" })} · {f.airline} {f.flight_number}
          </div>
          <div className="mt-0.5 flex items-center gap-2 text-[15px] font-semibold tracking-tight">
            <span>{time(f.departs_at)}</span>
            <span className="text-[11px] font-normal text-faint">{f.origin}</span>
            <span className="relative mx-1 h-px flex-1 bg-slate-300"><span className="absolute -top-2 left-1/2 -translate-x-1/2 bg-slate-50 px-1 text-[10.5px] font-normal text-muted">{hm(dur)}</span></span>
            <span className="text-[11px] font-normal text-faint">{f.destination}</span>
            <span>{time(f.arrives_at)}</span>
          </div>
        </div>
      </div>
      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
        <Badge tone="neutral">{f.pax} seats · {inr(f.per_pax_paise)} each</Badge>
        {f.pnrs > 1 && <Badge tone="violet">{f.pnrs} PNRs</Badge>}
        {f.is_lcc && <Badge tone="amber">Low-cost · paid last</Badge>}
        {spare != null && (
          <Badge tone={spare >= 0 ? "green" : "red"}>
            <Clock3 className="h-3 w-3" />
            {spare >= 0 ? `${hm(spare)} before cut-off` : `${hm(-spare)} late`}
          </Badge>
        )}
      </div>
    </div>
  );
}

function Mini({ label, value }: { label: string; value: number }) {
  return (
    <div>
      <div className="tnum text-[18px] font-semibold">{value}</div>
      <div className="text-muted">{label}</div>
    </div>
  );
}

function Fact({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <div className="text-[11.5px] text-muted">{label}</div>
      <div className="mt-0.5 font-medium text-ink">{value}</div>
    </div>
  );
}

