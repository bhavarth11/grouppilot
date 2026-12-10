"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { emit, on } from "@/lib/bus";
import { STEPS, type TourStep } from "@/components/tour/steps";

type TourCtx = {
  active: boolean;
  index: number;
  step: TourStep | null;
  running: boolean;
  startOpen: boolean;
  total: number;
  start: (i?: number) => void;
  next: () => void;
  back: () => void;
  goTo: (i: number) => void;
  exit: () => void;
  doStep: () => Promise<void>;
  openStart: () => void;
  closeStart: () => void;
  reset: () => Promise<void>;
};

const Ctx = createContext<TourCtx | null>(null);
const KEY = "gp-tour-v1";

export function TourProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const [active, setActive] = useState(false);
  const [index, setIndex] = useState(0);
  const [running, setRunning] = useState(false);
  const [startOpen, setStartOpen] = useState(false);
  const loaded = useRef(false);

  // Restore the tour after a reload; show "Start here" on a first visit.
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(KEY) ?? "null");
      if (saved) {
        setActive(!!saved.active);
        setIndex(Math.min(STEPS.length - 1, saved.index ?? 0));
      } else if (!new URLSearchParams(window.location.search).has("change")) {
        setStartOpen(true);
      }
    } catch {}
    loaded.current = true;
  }, []);

  useEffect(() => {
    if (loaded.current) localStorage.setItem(KEY, JSON.stringify({ active, index }));
  }, [active, index]);

  const step = active ? STEPS[index] : null;

  // Keep the page in step with the tour.
  useEffect(() => {
    if (step && path !== step.route) router.push(step.route);
    step?.onEnter?.();
    // Only when the step changes; the person may browse away and come back with the bar's button.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, index]);

  // Lets sticky panels sit below the guide bar while the tour runs.
  useEffect(() => {
    document.documentElement.dataset.tour = active ? "on" : "off";
  }, [active]);

  useEffect(() => {
    emit(`route:${path}`);
  }, [path]);

  useEffect(() => on("cmd:navigate", (href) => router.push(String(href))), [router]);

  // If an action ends without the event the step waits for (an error, a rollback), free the step's button.
  useEffect(
    () =>
      on("action-done", () => {
        window.setTimeout(() => setRunning(false), 1200);
      }),
    [],
  );

  // A step ends when the app reports it happened, whoever did it.
  useEffect(() => {
    if (!step?.waitFor) return;
    return on(step.waitFor, () => {
      setRunning(false);
      setIndex((i) => (STEPS[i]?.id === step.id ? Math.min(STEPS.length - 1, i + 1) : i));
    });
  }, [step]);

  const next = useCallback(() => setIndex((i) => Math.min(STEPS.length - 1, i + 1)), []);
  const back = useCallback(() => {
    setRunning(false);
    setIndex((i) => Math.max(0, i - 1));
  }, []);

  const doStep = useCallback(async () => {
    if (!step) return;
    if (!step.doIt) {
      next();
      return;
    }
    setRunning(true);
    try {
      await step.doIt();
      if (!step.waitFor) {
        setRunning(false);
        next();
      }
    } catch {
      setRunning(false);
    }
  }, [step, next]);

  const reset = useCallback(async () => {
    await api("/demo/reset", { method: "POST", body: "{}" });
    emit("demo-reset");
    setRunning(false);
    if (active) setIndex(0);
    router.push("/");
  }, [active, router]);

  const start = useCallback(
    async (i = 0) => {
      setStartOpen(false);
      if (i === 0) {
        await api("/demo/reset", { method: "POST", body: "{}" }).catch(() => {});
        emit("demo-reset");
      }
      setRunning(false);
      setIndex(i);
      setActive(true);
      router.push(STEPS[i].route);
    },
    [router],
  );

  // Arrow keys and space drive the demo when presenting.
  useEffect(() => {
    if (!active) return;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.closest("input, textarea, select, [contenteditable]")) return;
      if (e.key === "ArrowRight" || e.key === " " || e.key === "PageDown") {
        e.preventDefault();
        if (!running) doStep();
      } else if (e.key === "ArrowLeft" || e.key === "PageUp") {
        e.preventDefault();
        back();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active, running, doStep, back]);

  const value: TourCtx = {
    active,
    index,
    step,
    running,
    startOpen,
    total: STEPS.length,
    start,
    next,
    back,
    goTo: (i) => {
      setRunning(false);
      setIndex(i);
    },
    exit: () => {
      setActive(false);
      setRunning(false);
    },
    doStep,
    openStart: () => setStartOpen(true),
    closeStart: () => setStartOpen(false),
    reset,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useTour(): TourCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useTour outside TourProvider");
  return c;
}
