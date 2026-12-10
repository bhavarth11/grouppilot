"use client";

import { useRouter } from "next/navigation";
import { ArrowRight, Compass, Plane, RotateCcw, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useData } from "@/lib/store";
import { useTour } from "@/components/tour/TourProvider";
import { cx, Kbd } from "@/components/ui";

type Item = { id: string; label: string; hint?: string; group: string; icon: typeof Plane; run: () => void };

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const { overview } = useData();
  const tour = useTour();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  const items = useMemo<Item[]>(() => {
    const go = (href: string) => () => router.push(href);
    const trips: Item[] = (overview?.trips ?? []).map((t) => ({
      id: t.trip_id, label: t.name, hint: `${t.travellers} travellers · ${t.destination_name}`, group: "Trips", icon: Plane, run: go(`/trips/${t.trip_id}`),
    }));
    const pages: Item[] = [
      ["Overview", "/"], ["Trips", "/trips"], ["Approvals", "/approvals"], ["Bookings", "/bookings"], ["Disruptions", "/disruptions"],
      ["Guest payments", "/payments"], ["Policy and rules", "/policy"], ["Audit log", "/audit"], ["How it works", "/how-it-works"],
    ].map(([label, href]) => ({ id: href, label, group: "Go to", icon: ArrowRight, run: go(href) }));
    const actions: Item[] = [
      { id: "tour", label: "Start the guided demo", group: "Demo", icon: Compass, run: () => tour.start(0) },
      { id: "reset", label: "Reset the demo to the start", group: "Demo", icon: RotateCcw, run: () => tour.reset() },
    ];
    return [...trips, ...pages, ...actions];
  }, [overview, router, tour]);

  const shown = items.filter((i) => (i.label + " " + (i.hint ?? "")).toLowerCase().includes(q.toLowerCase()));

  useEffect(() => {
    if (open) {
      setQ("");
      setSel(0);
      setTimeout(() => input.current?.focus(), 10);
    }
  }, [open]);

  if (!open) return null;
  let lastGroup = "";
  return (
    <div className="fixed inset-0 z-[80] flex items-start justify-center bg-slate-900/30 pt-[12vh] backdrop-blur-[2px]" onClick={onClose}>
      <div className="w-[560px] animate-pop overflow-hidden rounded-2xl border border-line bg-white shadow-pop" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2.5 border-b border-line px-4">
          <Search className="h-4 w-4 text-faint" />
          <input
            ref={input}
            value={q}
            onChange={(e) => { setQ(e.target.value); setSel(0); }}
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(shown.length - 1, s + 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
              if (e.key === "Enter" && shown[sel]) { shown[sel].run(); onClose(); }
            }}
            placeholder="Search trips, pages and actions…"
            className="h-12 flex-1 bg-transparent text-[14px] outline-none placeholder:text-faint"
          />
          <Kbd>Esc</Kbd>
        </div>
        <div className="scroll-thin max-h-[360px] overflow-y-auto p-2">
          {shown.length === 0 && <div className="px-3 py-8 text-center text-[13px] text-muted">Nothing matches “{q}”.</div>}
          {shown.map((it, i) => {
            const header = it.group !== lastGroup ? it.group : null;
            lastGroup = it.group;
            const Icon = it.icon;
            return (
              <div key={it.id}>
                {header && <div className="px-2.5 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wider text-faint">{header}</div>}
                <button
                  onMouseEnter={() => setSel(i)}
                  onClick={() => { it.run(); onClose(); }}
                  className={cx("flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left text-[13.5px]", i === sel ? "bg-slate-100" : "")}
                >
                  <Icon className="h-4 w-4 text-slate-500" />
                  <span className="flex-1">{it.label}</span>
                  {it.hint && <span className="text-[12px] text-muted">{it.hint}</span>}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
