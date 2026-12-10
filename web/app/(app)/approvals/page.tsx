"use client";

import Link from "next/link";
import { BadgeCheck, ShieldCheck } from "lucide-react";
import { useData } from "@/lib/store";
import { inr, tidy } from "@/lib/format";
import { ButtonLink, Callout, Card, Empty, PageHeader, RuleChip, Skeleton } from "@/components/ui";

export default function ApprovalsPage() {
  const { overview } = useData();
  return (
    <div className="mx-auto max-w-[1360px] px-6 py-7">
      <PageHeader title="Approvals" sub="Changes the copilot (or a bot) proposed. Nothing here is booked until someone approves it." />
      <div className="mb-5">
        <Callout tone="neutral" icon={<ShieldCheck className="h-4 w-4 text-slate-500" />}>
          <span className="inline-flex items-center gap-1.5"><RuleChip>Rule</RuleChip></span> Approval happens only in GroupPilot, never in the copilot, a chat app or an MCP client. Each approval signs one exact plan, its total and the trip version.
        </Callout>
      </div>
      {!overview ? (
        <Skeleton className="h-32" />
      ) : overview.approvals.length === 0 ? (
        <Empty icon={<BadgeCheck className="h-5 w-5" />} title="Nothing waiting for approval" body="When the copilot proposes a booking or a rebooking, it shows up here." action={<ButtonLink href="/trips/trp_zenith_goa">Open the Zenith trip</ButtonLink>} />
      ) : (
        <Card className="divide-y divide-line-2">
          {overview.approvals.map((a) => (
            <div key={a.change_id} className="flex items-center gap-4 px-5 py-4">
              <span className="grid h-10 w-10 place-items-center rounded-xl bg-amber-50 text-amber-600"><BadgeCheck className="h-5 w-5" /></span>
              <div className="min-w-0 flex-1">
                <div className="text-[14px] font-semibold">{a.kind.includes("rebook") ? "Rebooking" : "Booking"} · {a.trip}</div>
                <div className="text-[12.5px] text-muted">{tidy(a.summary)} · <span className="font-mono text-[11.5px]">{a.change_id}</span></div>
              </div>
              <div className="text-right">
                <div className="tnum text-[16px] font-semibold">{inr(a.total_charge_paise)}</div>
                {a.total_refund_paise > 0 && <div className="tnum text-[12px] text-emerald-700">refunds {inr(a.total_refund_paise)}</div>}
              </div>
              <ButtonLink variant="dark" href={`/trips/${a.trip_id}?change=${a.change_id}`}>Review</ButtonLink>
            </div>
          ))}
        </Card>
      )}
      <p className="mt-4 text-[12px] text-muted">Approved changes move to <Link className="text-brand hover:underline" href="/bookings">Bookings</Link>.</p>
    </div>
  );
}
