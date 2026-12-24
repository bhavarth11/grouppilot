"use client";

import { ArrowRight, BedDouble, CalendarDays, Check, CircleAlert, Plane, Scale, Ticket } from "lucide-react";
import { dateRange, inr } from "@/lib/format";
import { AiChip, Badge, Button, Card, CardHeader, cx, Meter, RuleChip } from "@/components/ui";

export type MoveOption = {
  n: number;
  quote_id: string;
  start: string;
  end: string;
  hotel: string;
  hotel_stars: number;
  hotel_area: string;
  hotel_notes: string | null;
  room: string;
  cancel_by: string | null;
  total_paise: number;
  same_hotel: boolean;
  cancellation_paise: number;
  price_diff_paise: number;
  extra_paise: number;
  per_head_after_paise: number;
  budget_paise: number | null;
  late_groups: string[];
  flights: string[];
  things_to_do: { option_id: string; name: string; starts: string; included: boolean; per_head_paise: number }[] | null;
  lost_experiences: string[] | null;
};

export type MoveComparison = {
  current: { start: string; end: string; hotel: string | null; paid_paise: number };
  cancellation: { charge_paise: number; paid_paise: number; lines: { product: string; what: string; charge_paise: number; source: string }[] };
  travellers: number;
  options: MoveOption[];
  picked_quote_id: string | null;
  change_id: string | null;
};

const PRODUCT: Record<string, { label: string; icon: typeof Plane }> = {
  air: { label: "Flights", icon: Plane },
  hotel: { label: "Hotel", icon: BedDouble },
  transfer: { label: "Transfers", icon: ArrowRight },
  experience: { label: "Things to do", icon: Ticket },
};

function signed(paise: number) {
  return paise === 0 ? inr(0) : `${paise > 0 ? "+" : "−"}${inr(Math.abs(paise))}`;
}

/** Plans changed: the ways to move a booked trip, side by side, priced from TBO today. */
export function MoveOptions({ moves, busy, onPick }: { moves: MoveComparison; busy: boolean; onPick: (n: number) => void }) {
  const best = moves.options.reduce((a, o) => (o.extra_paise < a.extra_paise ? o : a), moves.options[0]);
  const byProduct = ["air", "hotel", "transfer", "experience"].map((p) => {
    const lines = moves.cancellation.lines.filter((l) => l.product === p);
    return { p, n: lines.length, charge: lines.reduce((a, l) => a + l.charge_paise, 0), source: lines[0]?.source };
  }).filter((x) => x.n > 0);

  return (
    <Card data-tour="move-options" className="overflow-hidden">
      <CardHeader
        icon={<CalendarDays className="h-4 w-4" />}
        title={`Plans changed: ${moves.options.length} ways to move the trip`}
        sub="Priced today for the new dates. Nothing is cancelled or booked until you approve one."
        right={<AiChip>Copilot</AiChip>}
      />

      <div data-tour="move-cost" className="grid gap-3 border-b border-line-2 bg-slate-50/60 px-5 py-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <div>
          <div className="text-[11.5px] font-medium uppercase tracking-wide text-faint">Booked today</div>
          <div className="mt-1 text-[14px] font-semibold">{dateRange(moves.current.start, moves.current.end)} · {moves.current.hotel}</div>
          <div className="text-[12.5px] text-muted">{inr(moves.current.paid_paise)} paid for {moves.travellers} travellers</div>
        </div>
        <div>
          <div className="flex items-center gap-2 text-[11.5px] font-medium uppercase tracking-wide text-faint">
            Cost of letting it go <RuleChip>TBO rules</RuleChip>
          </div>
          <div className="mt-1 text-[14px] font-semibold">{inr(moves.cancellation.charge_paise)} in cancellation charges</div>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-muted">
            {byProduct.map((x) => {
              const Icon = PRODUCT[x.p].icon;
              return (
                <span key={x.p} className="inline-flex items-center gap-1.5">
                  <Icon className="h-3.5 w-3.5 text-faint" />
                  {PRODUCT[x.p].label} {x.charge ? inr(x.charge) : "free"}
                  <span className="text-faint">({x.p === "air" ? `${x.n} PNRs, ` : ""}{x.source})</span>
                </span>
              );
            })}
          </div>
        </div>
      </div>

      <div className="grid gap-3 p-4 lg:grid-cols-3">
        {moves.options.map((o) => {
          const picked = moves.picked_quote_id === o.quote_id;
          const isBest = o.quote_id === best.quote_id;
          const budget = o.budget_paise ?? 0;
          return (
            <div
              key={o.quote_id}
              data-tour={`move-option-${o.n}`}
              className={cx(
                "flex flex-col rounded-xl border bg-white p-4 shadow-card transition-colors",
                picked ? "border-brand ring-2 ring-brand-100" : isBest ? "border-brand-200" : "border-line",
              )}
            >
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="whitespace-nowrap text-[12px] font-semibold text-muted">Option {o.n}</span>
                {isBest && !picked && <Badge tone="brand">Lowest extra cost</Badge>}
                {picked && <Badge tone="amber" dot>Waiting for approval</Badge>}
              </div>
              <div className="mt-1.5 text-[19px] font-semibold tracking-tight">{dateRange(o.start, o.end)}</div>
              <div className="mt-0.5 text-[13px] font-medium">{o.hotel}</div>
              <div className="text-[12px] text-muted">
                {o.hotel_stars}-star, {o.hotel_area} · {o.same_hotel ? "same hotel" : o.hotel_notes}
              </div>

              <dl className="mt-3 space-y-1.5 border-t border-line-2 pt-3 text-[12.5px] [&_dd]:whitespace-nowrap [&>div]:gap-3">
                <div className="flex justify-between"><dt className="text-muted">New trip</dt><dd className="tabular-nums">{inr(o.total_paise)}</dd></div>
                <div className="flex justify-between">
                  <dt className="text-muted">Price difference</dt>
                  <dd className={cx("tabular-nums", o.price_diff_paise <= 0 ? "text-emerald-700" : "text-amber-700")}>{signed(o.price_diff_paise)}</dd>
                </div>
                <div className="flex justify-between"><dt className="text-muted">Cancellation charges</dt><dd className="tabular-nums">+{inr(o.cancellation_paise)}</dd></div>
                <div className="flex justify-between border-t border-line-2 pt-1.5 text-[13.5px] font-semibold">
                  <dt>Extra to pay</dt><dd className="tabular-nums">{inr(o.extra_paise)}</dd>
                </div>
              </dl>

              <div className="mt-3">
                <div className="flex items-baseline justify-between text-[12px]">
                  <span className="text-muted">Per head, with charges</span>
                  <span className="font-medium tabular-nums">{inr(o.per_head_after_paise)}</span>
                </div>
                {budget > 0 && (
                  <>
                    <Meter className="mt-1.5" value={o.per_head_after_paise} max={budget} tone={o.per_head_after_paise <= budget ? "green" : "red"} />
                    <div className="mt-1 text-[11.5px] text-faint">Budget {inr(budget)} a head</div>
                  </>
                )}
              </div>

              <div className={cx("mt-3 flex items-center gap-1.5 text-[12px]", o.late_groups.length ? "text-amber-700" : "text-emerald-700")}>
                {o.late_groups.length ? <CircleAlert className="h-3.5 w-3.5" /> : <Check className="h-3.5 w-3.5" />}
                {o.late_groups.length ? `${o.late_groups.join(", ")} lands after the cut-off` : "Everyone lands before kickoff"}
              </div>

              {!!o.things_to_do?.length && (
                <div className="mt-3 border-t border-line-2 pt-3 text-[12px]">
                  <div className="text-muted">Things to do on day one, a head</div>
                  <ul className="mt-1 space-y-1">
                    {o.things_to_do.map((e) => (
                      <li key={e.option_id} className="flex justify-between gap-3">
                        <span>{e.name}{e.included && <span className="text-emerald-700"> · in the price</span>}</span>
                        <span className="whitespace-nowrap tabular-nums">{inr(e.per_head_paise)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {!!o.lost_experiences?.length && (
                <div className="mt-2 text-[12px] text-amber-700">No room that day for: {o.lost_experiences.join(", ")}</div>
              )}

              <div className="mt-auto pt-4">
                <Button
                  className="w-full justify-center"
                  variant={isBest ? "primary" : "secondary"}
                  size="sm"
                  disabled={busy || !!moves.change_id}
                  onClick={() => onPick(o.n)}
                  data-tour={isBest ? "move-pick" : undefined}
                >
                  {picked ? "Chosen" : `Choose option ${o.n}`}
                </Button>
              </div>
            </div>
          );
        })}
      </div>

      <div className="flex items-start gap-2 border-t border-line-2 px-5 py-3 text-[12px] text-muted">
        <Scale className="mt-0.5 h-3.5 w-3.5 shrink-0 text-faint" />
        <span>
          TBO can&apos;t amend a booking, so moving is cancel and rebook. The old bookings are cancelled only after the whole new trip is booked, so if the new one can&apos;t be booked, the original stays in place. Refunds go back to whoever paid; the company that asked for the change pays the charges.
        </span>
      </div>
    </Card>
  );
}
