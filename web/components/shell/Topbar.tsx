"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, CalendarClock, Compass, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { useData } from "@/lib/store";
import { useTour } from "@/components/tour/TourProvider";
import { Avatar, Button, Kbd } from "@/components/ui";
import { CommandPalette } from "@/components/shell/CommandPalette";

const TITLES: Record<string, string> = {
  "": "Overview",
  trips: "Trips",
  approvals: "Approvals",
  bookings: "Bookings",
  disruptions: "Disruptions",
  payments: "Guest payments",
  policy: "Policy and rules",
  audit: "Audit log",
  "how-it-works": "How it works",
};

export function Topbar() {
  const path = usePathname();
  const { demo, overview } = useData();
  const tour = useTour();
  const [palette, setPalette] = useState(false);
  const parts = path.split("/").filter(Boolean);
  const trip = parts[0] === "trips" && parts[1] ? overview?.trips.find((t) => t.trip_id === parts[1]) : null;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <header data-tour-chrome className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line bg-white/85 px-5 backdrop-blur-md">
      <div className="flex min-w-0 items-center gap-1.5 text-[13.5px]">
        <Link href={parts[0] ? `/${parts[0]}` : "/"} className={trip ? "text-muted hover:text-ink" : "font-medium text-ink"}>
          {TITLES[parts[0] ?? ""] ?? "GroupPilot"}
        </Link>
        {trip && (
          <>
            <span className="text-faint">/</span>
            <span className="truncate font-medium">{trip.name}</span>
          </>
        )}
      </div>

      <div className="ml-auto flex items-center gap-2">
        {demo?.now && (
          <span className="hidden items-center gap-1.5 rounded-lg bg-slate-100 px-2.5 py-1.5 text-[12px] text-slate-600 md:flex" title="The demo runs on a fixed date so the story always works">
            <CalendarClock className="h-3.5 w-3.5" />
            Demo date: {new Date(demo.now).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}
          </span>
        )}
        <button
          onClick={() => setPalette(true)}
          className="hidden h-8.5 w-56 items-center gap-2 whitespace-nowrap rounded-lg border border-line bg-white px-2.5 text-[13px] text-faint shadow-card hover:border-slate-300 md:flex"
        >
          <Search className="h-3.5 w-3.5" />
          Search or jump to…
          <span className="ml-auto flex gap-0.5"><Kbd>⌘</Kbd><Kbd>K</Kbd></span>
        </button>
        <button className="relative grid h-8.5 w-8.5 place-items-center rounded-lg text-slate-500 hover:bg-slate-100" aria-label="Notifications">
          <Bell className="h-4 w-4" />
          {(overview?.kpis.awaiting_count ?? 0) + (overview?.kpis.disruptions ?? 0) > 0 && (
            <span className="absolute right-2 top-2 h-1.5 w-1.5 rounded-full bg-rose-500 ring-2 ring-white" />
          )}
        </button>
        <Button variant="primary" onClick={() => tour.openStart()} data-tour="start-here">
          <Compass className="h-4 w-4" />
          Start here
        </Button>
        <div className="ml-1 flex items-center gap-2 border-l border-line pl-3">
          <Avatar text="FM" className="from-indigo-100 to-violet-200 text-indigo-800" />
          <div className="hidden leading-tight xl:block">
            <div className="text-[12.5px] font-medium">Farah Malik</div>
            <div className="text-[11px] text-muted">Group desk lead</div>
          </div>
        </div>
      </div>
      <CommandPalette open={palette} onClose={() => setPalette(false)} />
    </header>
  );
}
