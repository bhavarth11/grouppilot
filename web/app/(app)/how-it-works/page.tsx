"use client";

import { ArrowRight, Bot, Check, FileSignature, Mail, Radar, RotateCcw, ShieldCheck, Sparkles, Undo2 } from "lucide-react";
import { useTour } from "@/components/tour/TourProvider";
import { Button, Card, PageHeader, RuleChip } from "@/components/ui";

const FLOW = [
  { icon: Mail, title: "Brief", body: "An email or WhatsApp brief becomes a trip: travellers, households, payers, a land-by time." },
  { icon: Sparkles, title: "Plan", body: "The copilot searches TBO Air, Hotel and Transfer for every city and prices one quote." },
  { icon: FileSignature, title: "Approve", body: "One change with every step, check and payer split. The agent approves it in GroupPilot." },
  { icon: ShieldCheck, title: "Book", body: "Reversible steps first, tickets last. Any failure undoes what was done. Nothing books twice." },
  { icon: Radar, title: "Change", body: "New dates, another hotel or a cancelled flight: options with TBO's cancellation costs, and one approval." },
];

export default function HowItWorks() {
  const tour = useTour();
  return (
    <div className="mx-auto max-w-[1360px] px-6 py-7">
      <PageHeader
        title="How GroupPilot works"
        sub="The 30-second version. Take the guided demo to see each part live."
        right={<Button variant="primary" onClick={() => tour.start(0)}>Take the guided demo <ArrowRight className="h-3.5 w-3.5" /></Button>}
      />

      <Card className="p-6">
        <div className="text-[12px] font-semibold uppercase tracking-wider text-brand">The problem</div>
        <p className="mt-2 max-w-3xl text-[17px] font-medium leading-relaxed tracking-tight text-ink">
          A 28-person group trip takes a TBO agent hours of searches, spreadsheets and calls, then dozens of separate bookings where one failure
          halfway leaves the agency holding half a trip. Then the plans change: new dates, another hotel, a cancelled flight. Each change
          restarts the work, across every city, payer and cancellation rule.
        </p>
      </Card>

      <div className="mt-6 grid grid-cols-5 gap-3">
        {FLOW.map((f, i) => (
          <div key={f.title} className="relative">
            <Card className="h-full p-4">
              <div className="flex items-center gap-2">
                <span className="grid h-8 w-8 place-items-center rounded-lg bg-brand-50 text-brand"><f.icon className="h-4 w-4" /></span>
                <span className="text-[11px] font-semibold text-faint">0{i + 1}</span>
              </div>
              <div className="mt-3 text-[14px] font-semibold">{f.title}</div>
              <p className="mt-1 text-[12.5px] leading-relaxed text-muted">{f.body}</p>
            </Card>
            {i < FLOW.length - 1 && <ArrowRight className="absolute -right-[11px] top-1/2 z-10 h-4 w-4 -translate-y-1/2 rounded-full bg-canvas text-faint" />}
          </div>
        ))}
      </div>

      <div className="mt-6 grid gap-5 md:grid-cols-2">
        <Card className="p-5">
          <div className="flex items-center gap-2 text-[14px] font-semibold"><Bot className="h-4 w-4 text-brand" /> The copilot proposes</div>
          <ul className="mt-3 space-y-2 text-[13px] text-ink-2">
            {[
              "Claude Opus 5.5 with tools that can only read or propose",
              "Prices come only from TBO results; it never types a number",
              "Works the same from GroupPilot, a chat app or Claude (MCP)",
              "With no API key, a scripted copilot runs the same tools",
            ].map((x) => <li key={x} className="flex gap-2"><Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />{x}</li>)}
          </ul>
        </Card>
        <Card className="p-5">
          <div className="flex items-center gap-2 text-[14px] font-semibold"><ShieldCheck className="h-4 w-4 text-emerald-600" /> The safe write layer decides <RuleChip /></div>
          <ul className="mt-3 space-y-2 text-[13px] text-ink-2">
            {[
              ["Approval token signs the exact steps, total and trip version", FileSignature],
              ["Reversible steps first; tickets that can't be undone last", Undo2],
              ["Any failure rolls back what was done, in reverse order", RotateCcw],
              ["After a timeout, ask TBO before retrying: nothing books twice", Radar],
            ].map(([x, I]) => {
              const Icon = I as typeof Check;
              return <li key={x as string} className="flex gap-2"><Icon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-500" />{x as string}</li>;
            })}
          </ul>
        </Card>
      </div>

      <Card className="mt-6 p-5">
        <div className="text-[14px] font-semibold">Built on TBO&apos;s APIs</div>
        <div className="mt-3 grid grid-cols-3 gap-4 text-[12.5px]">
          {[
            ["Air", "Authenticate, Search, FareQuote, Book, Ticket, GetBookingDetails, ReleasePNRRequest, SendChangeRequest"],
            ["Hotel", "Search, PreBook, Book, BookingDetail, Cancel"],
            ["Transfer", "Search, Book, BookingDetail, Cancel"],
          ].map(([k, v]) => (
            <div key={k} className="rounded-lg bg-slate-50 p-3 ring-1 ring-inset ring-line-2">
              <div className="font-semibold">{k}</div>
              <div className="mt-1 font-mono text-[11.5px] leading-relaxed text-muted">{v}</div>
            </div>
          ))}
        </div>
        <p className="mt-3 text-[12px] text-muted">
          This demo runs on a mock that mirrors TBO&apos;s paths, fields and limits (9 passengers per PNR, low-cost fares can&apos;t be held, prices move at PreBook). Switching to TBO&apos;s sandbox is one setting. Transfers and things to do use our own API shape and sample data.
        </p>
      </Card>
    </div>
  );
}
