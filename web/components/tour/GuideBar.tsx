"use client";

import { useRouter } from "next/navigation";
import { ChevronDown, CircleHelp, Compass, Loader2, PlayCircle, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTour } from "@/components/tour/TourProvider";
import { STEPS, WHAT_IFS } from "@/components/tour/steps";
import { Button, cx } from "@/components/ui";

/** The strip under the top bar: where you are in the guided demo, or an invitation to start it. */
export function GuideBar() {
  const tour = useTour();
  const router = useRouter();
  const [menu, setMenu] = useState<"steps" | "whatif" | null>(null);
  const [dismissed, setDismissed] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => setDismissed(localStorage.getItem("gp-guide-dismissed") === "1"), []);
  useEffect(() => {
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setMenu(null);
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, []);

  const whatIfs = (
    <div className="relative">
      <button
        data-tour="whatifs"
        onClick={() => setMenu(menu === "whatif" ? null : "whatif")}
        className="flex items-center gap-1 rounded-md px-2 py-1 text-[12.5px] font-medium text-brand hover:bg-brand-50"
      >
        <CircleHelp className="h-3.5 w-3.5" /> What if…? <ChevronDown className="h-3 w-3" />
      </button>
      {menu === "whatif" && (
        <div className="absolute right-0 top-8 z-50 w-[380px] animate-pop rounded-xl border border-line bg-white p-1.5 shadow-pop">
          <div className="px-2.5 pb-1 pt-1.5 text-[11px] font-medium uppercase tracking-wider text-faint">Questions the jury asks, answered live</div>
          {WHAT_IFS.map((w) => (
            <button
              key={w.id}
              disabled={!!busy}
              onClick={async () => {
                setBusy(w.id);
                try {
                  const href = await w.run();
                  tour.exit();
                  setMenu(null);
                  router.push(href);
                } finally {
                  setBusy(null);
                }
              }}
              className="flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left hover:bg-slate-50"
            >
              {busy === w.id ? <Loader2 className="mt-0.5 h-4 w-4 animate-spin text-brand" /> : <PlayCircle className="mt-0.5 h-4 w-4 text-brand" />}
              <span>
                <span className="block text-[13px] font-medium">{w.label}</span>
                <span className="block text-[12px] leading-snug text-muted">{w.detail}</span>
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );

  if (!tour.active) {
    if (dismissed) return null;
    return (
      <div ref={ref} className="flex items-center gap-3 border-b border-brand-100 bg-gradient-to-r from-brand-50 via-white to-white px-5 py-2 text-[13px]">
        <Compass className="h-4 w-4 text-brand" />
        <span className="text-ink-2">
          <span className="font-semibold text-ink">New here?</span> Take the 3-minute guided demo: 28 people get booked, the client changes the dates, and one approval moves the whole trip.
        </span>
        <div className="ml-auto flex items-center gap-2">
          {whatIfs}
          <Button size="sm" variant="primary" onClick={() => tour.start(0)}>
            Walk me through it
          </Button>
          <button
            onClick={() => {
              localStorage.setItem("gp-guide-dismissed", "1");
              setDismissed(true);
            }}
            className="rounded-md p-1 text-faint hover:bg-slate-100"
            aria-label="Dismiss"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    );
  }

  const step = tour.step!;
  return (
    <div ref={ref} data-tour-chrome className="sticky top-14 z-20 flex items-center gap-4 border-b border-line bg-white/95 px-5 py-2 backdrop-blur-md">
      <div className="relative">
        <button onClick={() => setMenu(menu === "steps" ? null : "steps")} className="flex items-center gap-1.5 rounded-md px-1.5 py-1 text-[12.5px] font-semibold hover:bg-slate-100">
          <Compass className="h-4 w-4 text-brand" />
          Guided demo · {tour.index + 1} of {tour.total}
          <ChevronDown className="h-3 w-3 text-faint" />
        </button>
        {menu === "steps" && (
          <div className="absolute left-0 top-8 z-50 w-[300px] animate-pop rounded-xl border border-line bg-white p-1.5 shadow-pop">
            {STEPS.map((s, i) => (
              <button
                key={s.id}
                onClick={() => {
                  tour.goTo(i);
                  setMenu(null);
                }}
                className={cx("flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-[13px] hover:bg-slate-50", i === tour.index && "bg-brand-50")}
              >
                <span className={cx("grid h-5 w-5 place-items-center rounded-full text-[10.5px] font-semibold", i < tour.index ? "bg-emerald-500 text-white" : i === tour.index ? "bg-brand text-white" : "bg-slate-100 text-slate-500")}>
                  {i < tour.index ? "✓" : i + 1}
                </span>
                <span className="font-medium">{s.chapter}</span>
                <span className="truncate text-[12px] text-muted">{s.title}</span>
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="flex gap-1">
        {STEPS.map((s, i) => (
          <span key={s.id} className={cx("h-1.5 rounded-full transition-all", i === tour.index ? "w-5 bg-brand" : i < tour.index ? "w-1.5 bg-brand/50" : "w-1.5 bg-slate-200")} />
        ))}
      </div>
      <div className="min-w-0 flex-1 truncate text-[13px]">
        <span className="font-semibold">{step.title}.</span> <span className="text-muted">{step.body}</span>
      </div>
      <div className="flex items-center gap-1.5">
        {whatIfs}
        <Button size="sm" variant="primary" onClick={() => tour.doStep()} disabled={tour.running || tour.index === tour.total - 1}>
          {tour.running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
          {tour.running ? "Working…" : step.doLabel ? `${step.doLabel} →` : "Next →"}
        </Button>
        <button onClick={tour.exit} className="rounded-md px-2 py-1 text-[12.5px] text-muted hover:bg-slate-100 hover:text-ink">
          Exit
        </button>
      </div>
    </div>
  );
}
