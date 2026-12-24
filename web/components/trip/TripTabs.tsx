"use client";

import Link from "next/link";
import { Copy, ExternalLink, Search } from "lucide-react";
import { useMemo, useState } from "react";
import type { GuestLink, TripDetail } from "@/lib/api";
import { initials, inr } from "@/lib/format";
import { Avatar, Badge, Card, CardHeader, Empty, Meter } from "@/components/ui";

export function TravellersTable({ trip }: { trip: TripDetail }) {
  const [q, setQ] = useState("");
  const rows = useMemo(
    () => trip.traveller_list.filter((t) => (t.name + t.origin + (t.household ?? "")).toLowerCase().includes(q.toLowerCase())),
    [trip, q],
  );
  return (
    <Card>
      <CardHeader
        title="Travellers"
        sub={`${trip.travellers} people in ${new Set(trip.traveller_list.filter((t) => t.status === "active").map((t) => t.household)).size} households`}
        right={
          <div className="flex h-8 items-center gap-2 rounded-lg border border-line px-2.5 text-[12.5px]">
            <Search className="h-3.5 w-3.5 text-faint" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter" className="w-36 bg-transparent outline-none placeholder:text-faint" />
          </div>
        }
      />
      <div className="max-h-[560px] overflow-y-auto scroll-thin">
        <table className="w-full text-left text-[13px]">
          <thead className="sticky top-0 bg-white">
            <tr className="border-b border-line-2 text-[11.5px] uppercase tracking-wider text-faint">
              <th className="px-5 py-2 font-medium">Name</th>
              <th className="px-3 py-2 font-medium">From</th>
              <th className="px-3 py-2 font-medium">Household</th>
              <th className="px-3 py-2 font-medium">Type</th>
              <th className="px-5 py-2 font-medium">Pays</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((t) => (
              <tr key={t.id} className="border-b border-line-2 last:border-0 hover:bg-slate-50/70">
                <td className="px-5 py-2.5">
                  <div className="flex items-center gap-2.5">
                    <Avatar text={initials(t.name)} className="h-6 w-6 text-[9.5px]" />
                    <span className={t.status === "active" ? "font-medium" : "text-faint line-through"}>{t.name}</span>
                    {t.status !== "active" && <Badge tone="neutral">Dropped out</Badge>}
                  </div>
                </td>
                <td className="px-3 py-2.5"><span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11.5px] font-medium text-slate-600">{t.origin}</span></td>
                <td className="px-3 py-2.5 text-ink-2">{t.household}</td>
                <td className="px-3 py-2.5 capitalize text-muted">{t.pax_type}</td>
                <td className="px-5 py-2.5">{t.pays_own ? <Badge tone="amber">Own share</Badge> : <span className="text-muted">{trip.sponsor ?? "Household"}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export function PaymentsPanel({ links }: { links: GuestLink[] }) {
  const [copied, setCopied] = useState<string | null>(null);
  if (!links.length) return <Empty title="No guest links yet" body="Each payer gets a private link once the trip has a quote." />;
  const owed = links.reduce((a, l) => a + l.owed_paise, 0);
  const paid = links.reduce((a, l) => a + Math.min(l.paid_paise, l.owed_paise), 0);
  return (
    <Card>
      <CardHeader
        title="Guest links and payments"
        sub="Each sponsor or household sees only its own share, and pays from its link"
        right={<div className="text-right text-[12px]"><div className="tnum font-semibold text-ink">{inr(paid)} of {inr(owed)}</div><Meter value={paid} max={owed} tone="green" className="mt-1 w-32" /></div>}
      />
      <table className="w-full text-left text-[13px]">
        <thead>
          <tr className="border-b border-line-2 text-[11.5px] uppercase tracking-wider text-faint">
            <th className="px-5 py-2 font-medium">Payer</th>
            <th className="px-3 py-2 text-right font-medium">Owes</th>
            <th className="px-3 py-2 font-medium">Status</th>
            <th className="px-5 py-2 text-right font-medium">Link</th>
          </tr>
        </thead>
        <tbody>
          {links.map((l) => {
            const full = l.owed_paise > 0 && l.paid_paise >= l.owed_paise;
            return (
              <tr key={l.token} className="border-b border-line-2 last:border-0">
                <td className="px-5 py-2.5">
                  <div className="font-medium">{l.name}</div>
                  <div className="text-[12px] text-muted">{l.kind === "payer" ? "Sponsor" : `${l.travellers} travelling`}</div>
                </td>
                <td className="tnum px-3 py-2.5 text-right">{l.owed_paise > 0 ? inr(l.owed_paise) : <span className="text-muted">Covered</span>}</td>
                <td className="px-3 py-2.5">
                  {l.owed_paise === 0 ? <Badge tone="neutral">Nothing due</Badge> : full ? <Badge tone="green" dot>Paid</Badge> : l.paid_paise > 0 ? <Badge tone="amber">Part paid</Badge> : <Badge tone="neutral" dot>Not paid</Badge>}
                </td>
                <td className="px-5 py-2.5">
                  <div className="flex justify-end gap-1">
                    <button
                      onClick={() => {
                        navigator.clipboard?.writeText(window.location.origin + l.path);
                        setCopied(l.token);
                        setTimeout(() => setCopied(null), 1500);
                      }}
                      className="flex items-center gap-1 rounded-md px-2 py-1 text-[12px] text-muted hover:bg-slate-100 hover:text-ink"
                    >
                      <Copy className="h-3 w-3" /> {copied === l.token ? "Copied" : "Copy"}
                    </button>
                    <Link href={l.path} target="_blank" className="flex items-center gap-1 rounded-md px-2 py-1 text-[12px] font-medium text-brand hover:bg-brand-50">
                      Open <ExternalLink className="h-3 w-3" />
                    </Link>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Card>
  );
}
