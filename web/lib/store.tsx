"use client";

// The desk overview (trips, approvals, activity), shared by the sidebar badges and every page. Pages call
// refresh() after anything that changes it.

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, type Overview } from "@/lib/api";
import { on } from "@/lib/bus";

type DemoState = { now: string; bookings: number; cancelled_flights: string[]; fail_switches: unknown[] } | null;
type Ctx = {
  overview: Overview | null;
  demo: DemoState;
  copilotMode: string | null;
  error: string | null;
  refresh: () => Promise<void>;
};

const DataCtx = createContext<Ctx>({ overview: null, demo: null, copilotMode: null, error: null, refresh: async () => {} });

export function DataProvider({ children }: { children: ReactNode }) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [demo, setDemo] = useState<DemoState>(null);
  const [copilotMode, setMode] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [o, d] = await Promise.all([api<Overview>("/views/overview"), api<DemoState>("/demo/state").catch(() => null)]);
      setOverview(o);
      setDemo(d);
      setError(null);
    } catch (e) {
      setError(String(e));
    }
  }, []);

  useEffect(() => {
    refresh();
    api<{ copilot: string }>("/health").then((h) => setMode(h.copilot)).catch(() => {});
    const offs = ["plan-ready", "change-proposed", "executed", "rolled-back", "demo-reset", "flight-cancelled", "paid"].map((e) => on(e, () => refresh()));
    return () => offs.forEach((f) => f());
  }, [refresh]);

  return <DataCtx.Provider value={{ overview, demo, copilotMode, error, refresh }}>{children}</DataCtx.Provider>;
}

export const useData = () => useContext(DataCtx);
