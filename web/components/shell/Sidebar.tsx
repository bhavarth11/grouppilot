"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BadgeCheck,
  BookOpen,
  CalendarCheck2,
  ChevronsUpDown,
  LayoutDashboard,
  Plane,
  ScrollText,
  ShieldCheck,
  TriangleAlert,
  Wallet,
} from "lucide-react";
import { useData } from "@/lib/store";
import { cx } from "@/components/ui";

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cx("grid h-8 w-8 place-items-center rounded-[9px] bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,.25),0_1px_2px_rgba(0,0,0,.2)]", className)}>
      <svg viewBox="0 0 24 24" className="h-[18px] w-[18px]" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M3 13.5 21 6l-5.5 15-3.2-6.3z" />
        <path d="m12.3 14.7 3.2-3.2" />
      </svg>
    </span>
  );
}

export function Sidebar() {
  const path = usePathname();
  const { overview, copilotMode } = useData();
  const k = overview?.kpis;
  const items = [
    { href: "/", label: "Overview", icon: LayoutDashboard },
    { href: "/trips", label: "Trips", icon: Plane, count: k?.trips },
    { href: "/approvals", label: "Approvals", icon: BadgeCheck, count: k?.awaiting_count, alert: (k?.awaiting_count ?? 0) > 0 ? "amber" : undefined },
    { href: "/bookings", label: "Bookings", icon: CalendarCheck2 },
    { href: "/disruptions", label: "Disruptions", icon: TriangleAlert, count: k?.disruptions || undefined, alert: (k?.disruptions ?? 0) > 0 ? "red" : undefined },
    { href: "/payments", label: "Guest payments", icon: Wallet },
  ];
  const govern = [
    { href: "/policy", label: "Policy and rules", icon: ShieldCheck },
    { href: "/audit", label: "Audit log", icon: ScrollText },
    { href: "/how-it-works", label: "How it works", icon: BookOpen },
  ];
  const active = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));

  return (
    <aside className="sticky top-0 hidden h-screen w-[248px] shrink-0 flex-col border-r border-line bg-[#fbfbfc] lg:flex">
      <div className="flex items-center gap-2.5 px-4 pb-3 pt-4">
        <Logo />
        <div className="leading-tight">
          <div className="text-[15px] font-semibold tracking-tight">GroupPilot</div>
          <div className="text-[11.5px] text-muted">for TBO agencies</div>
        </div>
      </div>

      <button className="mx-3 mb-3 flex items-center gap-2.5 rounded-lg border border-line bg-white px-2.5 py-2 text-left shadow-card hover:bg-slate-50">
        <span className="grid h-6 w-6 place-items-center rounded-md bg-emerald-600 text-[10px] font-bold text-white">GD</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[12.5px] font-medium">Mumbai group desk</span>
          <span className="block text-[11px] text-muted">Serving 2 TBO agencies</span>
        </span>
        <ChevronsUpDown className="h-3.5 w-3.5 text-faint" />
      </button>

      <nav className="scroll-thin flex-1 space-y-0.5 overflow-y-auto px-3">
        <div className="px-2 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wider text-faint">Desk</div>
        {items.map((it) => (
          <NavItem key={it.href} {...it} active={active(it.href)} />
        ))}
        <div className="px-2 pb-1 pt-5 text-[11px] font-medium uppercase tracking-wider text-faint">Control</div>
        {govern.map((it) => (
          <NavItem key={it.href} {...it} active={active(it.href)} />
        ))}
      </nav>

      <div className="m-3 rounded-xl border border-line bg-white p-3 shadow-card">
        <div className="flex items-center gap-2 text-[12px] font-medium">
          <span className="relative flex h-2 w-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" />
          </span>
          Connected to TBO
          <span className="ml-auto rounded bg-slate-100 px-1.5 text-[10.5px] text-slate-600">mock</span>
        </div>
        <div className="mt-1.5 text-[11.5px] leading-snug text-muted">
          Air, Hotel and Transfer APIs. Copilot: {copilotMode === "live" ? "Claude Opus 5.5" : "scripted demo"}.
        </div>
      </div>
    </aside>
  );
}

function NavItem({ href, label, icon: Icon, count, alert, active }: { href: string; label: string; icon: typeof Plane; count?: number; alert?: string; active: boolean }) {
  return (
    <Link
      href={href}
      data-tour={`nav-${href.replace("/", "") || "home"}`}
      className={cx(
        "group flex items-center gap-2.5 rounded-lg px-2.5 py-[7px] text-[13.5px] font-medium transition-colors",
        active ? "bg-white text-ink shadow-card ring-1 ring-line" : "text-ink-2 hover:bg-slate-100/80",
      )}
    >
      <Icon className={cx("h-4 w-4", active ? "text-brand" : "text-slate-500 group-hover:text-slate-700")} strokeWidth={1.9} />
      <span className="flex-1">{label}</span>
      {count != null && count > 0 && (
        <span
          className={cx(
            "tnum min-w-5 rounded-full px-1.5 text-center text-[11px] font-semibold",
            alert === "amber" ? "bg-amber-100 text-amber-800" : alert === "red" ? "bg-rose-100 text-rose-700" : "bg-slate-100 text-slate-600",
          )}
        >
          {count}
        </span>
      )}
    </Link>
  );
}
