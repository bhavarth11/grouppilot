"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import { emit } from "@/lib/bus";
import { useData } from "@/lib/store";
import { useTour } from "@/components/tour/TourProvider";

/** Presenter controls along the bottom edge, kept apart from the product UI. */
export function DemoBar() {
  const tour = useTour();
  const router = useRouter();
  const { demo, copilotMode } = useData();
  const [hidden, setHidden] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  if (hidden) {
    return (
      <button onClick={() => setHidden(false)} className="fixed bottom-2 left-2 z-40 rounded-md bg-white/90 px-2 py-1 text-[11px] text-muted shadow-card ring-1 ring-line">
        Demo controls
      </button>
    );
  }
  const act = async (label: string, fn: () => Promise<unknown>) => {
    try {
      await fn();
      setNote(label);
      setTimeout(() => setNote(null), 2500);
    } catch (e) {
      setNote(String(e));
    }
  };
  const armed = (demo?.fail_switches?.length ?? 0) > 0;
  return (
    <div className="sticky bottom-0 z-30 flex items-center gap-3 border-t border-line bg-white/90 px-5 py-1.5 text-[11.5px] text-muted backdrop-blur">
      <span className="font-medium text-ink-2">Demo</span>
      <button className="underline decoration-line underline-offset-2 hover:text-ink" onClick={() => act("Demo reset", tour.reset)}>
        Reset
      </button>
      <button
        className="underline decoration-line underline-offset-2 hover:text-ink"
        onClick={() => act("TBO will reject the next ticket", () => api("/demo/fail-next", { method: "POST", body: JSON.stringify({ endpoint: "Air.Ticket", mode: "sold_out", times: 1 }) }))}
      >
        Fail the next ticket
      </button>
      <button
        className="underline decoration-line underline-offset-2 hover:text-ink"
        onClick={() =>
          act("IndiGo 6E 2134 cancelled on TBO", async () => {
            await api("/demo/cancel-flight", { method: "POST", body: JSON.stringify({ airline: "6E", number: "2134", date: "2027-01-14" }) });
            emit("flight-cancelled");
            router.refresh();
          })
        }
      >
        Cancel 6E 2134
      </button>
      <button className="underline decoration-line underline-offset-2 hover:text-ink" onClick={() => setHidden(true)}>
        Hide
      </button>
      {armed && <span className="rounded bg-amber-100 px-1.5 py-px text-amber-800">failure armed</span>}
      {note && <span className="animate-fade-in rounded bg-slate-900 px-2 py-px text-white">{note}</span>}
      <span className="ml-auto hidden md:inline">
        Prototype for TBO VoyageHack 4.0 · TBO APIs mocked with TBO&apos;s paths and limits · copilot {copilotMode === "live" ? "live on Claude" : "scripted (no API key)"} · all people fictional
      </span>
    </div>
  );
}
