"use client";

// The guest link: a household's (or a sponsor's) own view of the trip, what they owe, and a mock Pay button.
// No money moves: paying records a payment line against their wallet.

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { BedDouble, Bus, CalendarDays, CircleCheck, Lock, MapPin, Plane, ShieldCheck } from "lucide-react";
import { api, type GuestView } from "@/lib/api";
import { emit } from "@/lib/bus";
import { CITY, day, inr, initials } from "@/lib/format";
import { Logo } from "@/components/shell/Sidebar";
import { Avatar, Badge, Button, Card, Skeleton } from "@/components/ui";

const PRODUCT = { air: { label: "Flight", icon: Plane }, hotel: { label: "Hotel", icon: BedDouble }, transfer: { label: "Transfer", icon: Bus } } as const;

export default function GuestPage() {
  const { token } = useParams<{ token: string }>();
  const [view, setView] = useState<GuestView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(() => {
    api<GuestView>(`/guest/${token}`).then(setView).catch((e) => setError(String(e)));
  }, [token]);
  useEffect(load, [load]);

  async function pay() {
    if (!view) return;
    setBusy(true);
    try {
      const paid = view.due_paise;
      setView(await api<GuestView>(`/guest/${token}/pay`, { method: "POST", body: "{}" }));
      setDone(`Paid ${inr(paid)}. This is a demo: no money moved.`);
      emit("paid");
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-screen bg-gradient-to-b from-indigo-50/60 via-canvas to-canvas">
      <header className="mx-auto flex max-w-[560px] items-center gap-2.5 px-5 pt-6">
        <Logo className="h-7 w-7" />
        <div className="text-[13px] leading-tight">
          <div className="font-semibold">{view?.trip.agency ?? "Your travel agent"}</div>
          <div className="text-[11.5px] text-muted">Trip link · powered by GroupPilot</div>
        </div>
        <Badge tone="neutral" className="ml-auto"><Lock className="h-3 w-3" /> Private link</Badge>
      </header>

      <main className="mx-auto max-w-[560px] px-5 pb-12 pt-5">
        {error && <Card className="p-5 text-[13.5px] text-rose-700">{error.replace(/^\d+ /, "")}</Card>}
        {!view && !error && <Skeleton className="h-80 rounded-2xl" />}
        {view && (
          <div className="space-y-4">
            <Card className="overflow-hidden">
              <div className="bg-gradient-to-br from-indigo-600 to-violet-600 px-5 py-5 text-white">
                <div className="text-[12px] font-medium text-white/75">{view.trip.name}</div>
                <div className="mt-1 text-[22px] font-semibold tracking-tight">Hi, {view.name.replace(/ household$/, "")}</div>
                <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-white/85">
                  <span className="flex items-center gap-1.5"><CalendarDays className="h-3.5 w-3.5" />{day(view.trip.start_date)} – {day(view.trip.end_date, { day: "numeric", month: "short", year: "numeric" })}</span>
                  <span className="flex items-center gap-1.5"><MapPin className="h-3.5 w-3.5" />{CITY[view.trip.destination] ?? view.trip.destination}</span>
                </div>
              </div>
              {view.travellers.length > 0 && (
                <div className="px-5 py-4">
                  <div className="text-[11.5px] font-medium uppercase tracking-wider text-faint">Travelling</div>
                  <ul className="mt-2 space-y-2">
                    {view.travellers.map((t) => (
                      <li key={t.name} className="flex items-center gap-2.5 text-[13.5px]">
                        <Avatar text={initials(t.name)} className="h-7 w-7" />
                        <span className="flex-1 font-medium">{t.name}{t.pax_type !== "adult" ? <span className="font-normal text-muted"> ({t.pax_type})</span> : null}</span>
                        <span className="text-[12px] text-muted">from {CITY[t.origin] ?? t.origin}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </Card>

            {!view.quote_id && <Card className="p-5 text-[13.5px] text-muted">Your agent is still putting the trip together. Check back soon.</Card>}

            {view.lines.length > 0 && (
              <Card>
                <div className="border-b border-line-2 px-5 py-3 text-[13.5px] font-semibold">What you pay for</div>
                <ul className="divide-y divide-line-2">
                  {view.lines.map((l, i) => {
                    const P = PRODUCT[l.product as keyof typeof PRODUCT] ?? PRODUCT.air;
                    return (
                      <li key={i} className="flex items-start gap-3 px-5 py-3">
                        <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-slate-100 text-slate-600"><P.icon className="h-4 w-4" /></span>
                        <div className="min-w-0 flex-1">
                          <div className="text-[13.5px] font-medium">{l.description}{l.is_topup && <Badge tone="amber" className="ml-2">Top-up</Badge>}</div>
                          <div className="mt-0.5 text-[12px] text-muted">
                            {P.label} · {l.travellers} {l.travellers === 1 ? "person" : "people"}
                            {l.cancel_by ? ` · free cancellation until ${day(l.cancel_by)}` : ""}
                            {!l.refundable && l.product === "air" ? " · ticketed once paid" : ""}
                          </div>
                        </div>
                        <div className="tnum text-[13.5px] font-medium">{inr(l.amount_paise)}</div>
                      </li>
                    );
                  })}
                </ul>
              </Card>
            )}

            {view.covered_by.map((c) => (
              <div key={c.payer} className="flex items-center gap-3 rounded-xl bg-emerald-50 px-4 py-3 text-[13px] text-emerald-900 ring-1 ring-inset ring-emerald-200">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                <span><b>{c.payer}</b> is covering {view.lines.length ? "the rest" : "your trip"}: {inr(c.amount_paise)}.</span>
              </div>
            ))}

            {view.quote_id && (view.owed_paise > 0 || view.paid_paise > 0) && (
              <Card className="p-5">
                <div className="flex justify-between text-[13px] text-muted"><span>Your share</span><span className="tnum">{inr(view.owed_paise)}</span></div>
                {view.paid_paise > 0 && <div className="mt-1 flex justify-between text-[13px] text-muted"><span>Paid</span><span className="tnum">−{inr(view.paid_paise)}</span></div>}
                <div className="mt-3 flex items-baseline justify-between border-t border-line-2 pt-3">
                  <span className="text-[14px] font-semibold">Due now</span>
                  <span className="tnum text-[26px] font-semibold tracking-tight">{inr(view.due_paise)}</span>
                </div>
                {view.due_paise > 0 ? (
                  <Button variant="primary" size="lg" className="mt-4 w-full" disabled={busy} onClick={pay}>{busy ? "Paying…" : `Pay ${inr(view.due_paise)} with UPI`}</Button>
                ) : (
                  <div className="mt-4 flex items-center justify-center gap-2 rounded-lg bg-emerald-50 py-2.5 text-[13.5px] font-medium text-emerald-700"><CircleCheck className="h-4 w-4" /> All paid. Thank you!</div>
                )}
                <p className="mt-2 text-center text-[11.5px] text-muted">Demo payment: nothing is charged.</p>
                {done && <p className="mt-2 text-center text-[12.5px] font-medium text-emerald-700">{done}</p>}
              </Card>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
