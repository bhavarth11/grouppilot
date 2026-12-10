"use client";

import { Banknote, Gauge, Hotel, Plane, Power, ShieldCheck, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { emit } from "@/lib/bus";
import { Badge, Button, Card, CardHeader, PageHeader, RuleChip, Skeleton } from "@/components/ui";

type Policy = Record<string, Record<string, unknown>>;

const SECTIONS: { key: string; title: string; icon: typeof Plane; rules: Record<string, string> }[] = [
  { key: "approvals", title: "Approvals", icon: ShieldCheck, rules: {
    token_ttl_minutes: "An approval expires after this many minutes",
    require_agent_for_all: "Every write needs an agent's approval in GroupPilot; bots and the copilot only propose",
    second_approver_above_inr: "Changes above this amount (₹) need a second agent",
    void_on_price_move: "If TBO moves a price at PreBook or FareQuote, the approval is void",
  } },
  { key: "execution", title: "Execution", icon: Zap, rules: {
    max_attempts: "Attempts per step before giving up",
    reconcile_before_retry: "After a timeout, ask TBO what happened before retrying",
    stop_on_first_irreversible_failure: "Stop at the first failure that can't be undone",
  } },
  { key: "air", title: "Air", icon: Plane, rules: {
    max_pax_per_pnr: "TBO books at most this many passengers per PNR",
    lcc_ticket_only_when_paid: "Low-cost fares can't be held: ticket only paid travellers",
    hold_fsc_until_hours_before_last_ticket: "Hold full-service fares until this many hours before the ticketing deadline",
  } },
  { key: "hotel", title: "Hotel", icon: Hotel, rules: {
    group_desk_rooms: "More rooms than this at one hotel goes to TBO's group desk as a request",
    prefer_refundable: "Prefer refundable rates",
    warn_cancel_deadline_hours: "Warn this many hours before a free-cancellation deadline",
  } },
  { key: "money", title: "Money", icon: Banknote, rules: {
    default_markup_pct: "Default agency markup (%)",
    max_markup_pct: "Highest markup allowed (%)",
    rollback_penalty_payer: "Who pays a cancellation charge caused by our own rollback",
  } },
  { key: "disruption", title: "Disruptions", icon: Gauge, rules: {
    search_next_day: "If the cancelled day is full, search the next day too",
    max_options: "Rebooking options shown per cancelled flight",
  } },
];

function show(v: unknown) {
  if (typeof v === "boolean") return v ? <Badge tone="green">On</Badge> : <Badge tone="neutral">Off</Badge>;
  if (typeof v === "number") return <span className="tnum font-semibold">{v.toLocaleString("en-IN")}</span>;
  return <span className="font-medium">{String(v)}</span>;
}

export default function PolicyPage() {
  const [p, setP] = useState<Policy | null>(null);
  const load = () => api<Policy>("/ops/policy").then(setP);
  useEffect(() => { load(); }, []);
  const kill = !!p?.kill_switch?.enabled;
  return (
    <div className="mx-auto max-w-[1360px] px-6 py-7">
      <PageHeader title="Policy and rules" sub="What the safe write layer enforces on every change. Read from policy/policy.yaml; no rule lives in code." />
      <Card className="mb-6 flex items-center gap-4 px-5 py-4">
        <span className={`grid h-10 w-10 place-items-center rounded-xl ${kill ? "bg-rose-50 text-rose-600" : "bg-emerald-50 text-emerald-600"}`}><Power className="h-5 w-5" /></span>
        <div className="flex-1">
          <div className="text-[14px] font-semibold">Kill switch {kill ? "on: nothing executes" : "off"}</div>
          <div className="text-[12.5px] text-muted">When on, the copilot can still plan and propose, but no approved change runs against TBO.</div>
        </div>
        <Button variant={kill ? "primary" : "danger"} onClick={async () => { await api("/ops/kill-switch", { method: "POST", body: JSON.stringify({ enabled: !kill }) }); await load(); emit("demo-reset-soft"); }}>
          {kill ? "Turn it off" : "Turn it on"}
        </Button>
      </Card>
      {!p ? <Skeleton className="h-64" /> : (
        <div className="grid gap-5 md:grid-cols-2">
          {SECTIONS.map((s) => (
            <Card key={s.key}>
              <CardHeader icon={<s.icon className="h-4 w-4" />} title={s.title} right={<RuleChip>Policy</RuleChip>} />
              <ul className="divide-y divide-line-2">
                {Object.entries(s.rules).map(([k, label]) => (
                  <li key={k} className="flex items-center gap-4 px-5 py-2.5 text-[13px]">
                    <span className="flex-1 text-ink-2">{label}</span>
                    {show(p[s.key]?.[k])}
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
