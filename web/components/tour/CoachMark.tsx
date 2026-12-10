"use client";

import { usePathname } from "next/navigation";
import { ArrowLeft, ArrowRight, Loader2, MousePointerClick, X } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useTour } from "@/components/tour/TourProvider";
import { Button, Kbd } from "@/components/ui";

type Rect = { top: number; left: number; width: number; height: number };
const W = 360;

/** The spotlight on the step's element and the card beside it. Clicks pass through to the page. */
export function CoachMark() {
  const tour = useTour();
  const path = usePathname();
  const step = tour.step;
  const [rect, setRect] = useState<Rect | null>(null);
  const [drawerLeft, setDrawerLeft] = useState<number | null>(null);
  const [hidden, setHidden] = useState(false);
  const card = useRef<HTMLDivElement>(null);
  const [cardH, setCardH] = useState(220);

  useEffect(() => setHidden(false), [tour.index]);

  // Find the target, mark it, keep its position current.
  useEffect(() => {
    if (!step || path !== step.route) {
      setRect(null);
      return;
    }
    let el: HTMLElement | null = null;
    let raf = 0;
    let scrolled = false;
    const tick = () => {
      const found = document.querySelector<HTMLElement>(`[data-tour="${step.target}"]`);
      if (found !== el) {
        el?.removeAttribute("data-tour-active");
        el = found;
        el?.setAttribute("data-tour-active", "true");
        scrolled = false;
      }
      if (el) {
        if (!scrolled) {
          el.scrollIntoView({ block: "center", behavior: "smooth" });
          scrolled = true;
        }
        const r = el.getBoundingClientRect();
        setRect((p) => (p && p.top === r.top && p.left === r.left && p.width === r.width && p.height === r.height ? p : { top: r.top, left: r.left, width: r.width, height: r.height }));
        // Inside the review drawer, the card sits beside the drawer instead of covering it.
        setDrawerLeft(el.closest("[data-drawer]")?.getBoundingClientRect().left ?? null);
      } else {
        setRect(null);
      }
      raf = window.setTimeout(tick, 120) as unknown as number;
    };
    tick();
    return () => {
      clearTimeout(raf);
      el?.removeAttribute("data-tour-active");
    };
  }, [step, path]);

  useLayoutEffect(() => {
    if (card.current) setCardH(card.current.offsetHeight);
  });

  if (!step || hidden || path !== step.route) return null;

  // Place the card to the side with room, else below or above, else centred.
  const vw = typeof window !== "undefined" ? window.innerWidth : 1440;
  const vh = typeof window !== "undefined" ? window.innerHeight : 900;
  let pos: { top: number; left: number };
  if (!rect) {
    pos = { top: vh / 2 - cardH / 2, left: vw / 2 - W / 2 };
  } else if (drawerLeft !== null && drawerLeft - 24 - W > 12) {
    pos = { left: drawerLeft - 24 - W, top: clamp(rect.top + rect.height / 2 - cardH / 2, 70, vh - cardH - 16) };
  } else if (rect.left + rect.width + 16 + W < vw - 12) {
    pos = { left: rect.left + rect.width + 16, top: clamp(rect.top + rect.height / 2 - cardH / 2, 70, vh - cardH - 16) };
  } else if (rect.left - 16 - W > 12) {
    pos = { left: rect.left - 16 - W, top: clamp(rect.top + rect.height / 2 - cardH / 2, 70, vh - cardH - 16) };
  } else if (rect.top + rect.height + 16 + cardH < vh) {
    pos = { top: rect.top + rect.height + 14, left: clamp(rect.left + rect.width / 2 - W / 2, 12, vw - W - 12) };
  } else {
    pos = { top: clamp(rect.top - cardH - 14, 70, vh - cardH - 16), left: clamp(rect.left + rect.width / 2 - W / 2, 12, vw - W - 12) };
  }

  return (
    <>
      {rect && (
        <div
          className="pointer-events-none fixed z-[60] rounded-[12px] transition-all duration-300"
          style={{ top: rect.top - 6, left: rect.left - 6, width: rect.width + 12, height: rect.height + 12, boxShadow: "0 0 0 9999px rgba(15,23,42,0.28)" }}
        />
      )}
      <div
        ref={card}
        key={step.id}
        className="fixed z-[70] animate-pop rounded-2xl border border-line bg-white p-5 shadow-pop transition-[top,left] duration-300"
        style={{ width: W, top: pos.top, left: pos.left }}
      >
        <button onClick={() => setHidden(true)} className="absolute right-3 top-3 rounded-md p-1 text-faint hover:bg-slate-100 hover:text-ink" aria-label="Hide tip">
          <X className="h-3.5 w-3.5" />
        </button>
        <div className="text-[10.5px] font-semibold uppercase tracking-[0.08em] text-brand">
          Step {tour.index + 1} of {tour.total} · {step.chapter}
        </div>
        <div className="mt-1 pr-5 text-[16px] font-semibold leading-snug tracking-tight">{step.title}</div>
        <p className="mt-2 text-[13.5px] leading-relaxed text-ink-2">{step.body}</p>
        {step.behind && (
          <div className="mt-3 rounded-lg bg-slate-50 px-3 py-2.5 text-[12.5px] leading-relaxed text-ink-2 ring-1 ring-inset ring-line-2">
            <span className="font-semibold text-ink">Behind the scenes. </span>
            {step.behind}
          </div>
        )}
        {step.clickHint && !tour.running && (
          <div className="mt-3 flex items-center gap-1.5 text-[12px] text-muted">
            <MousePointerClick className="h-3.5 w-3.5" /> {step.clickHint} Or let the demo do it.
          </div>
        )}
        <div className="mt-4 flex items-center gap-2">
          <span className="flex items-center gap-1 text-[11.5px] text-faint">
            <Kbd>←</Kbd>
            <Kbd>→</Kbd>
          </span>
          <div className="ml-auto flex gap-2">
            <Button size="sm" onClick={tour.back} disabled={tour.index === 0 || tour.running}>
              <ArrowLeft className="h-3.5 w-3.5" /> Back
            </Button>
            {tour.index < tour.total - 1 ? (
              <Button size="sm" variant="primary" onClick={() => tour.doStep()} disabled={tour.running} data-testid="tour-next">
                {tour.running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                {tour.running ? "Working…" : step.doLabel ?? "Next"}
                {!tour.running && <ArrowRight className="h-3.5 w-3.5" />}
              </Button>
            ) : (
              <Button size="sm" variant="primary" onClick={tour.exit}>
                Finish
              </Button>
            )}
          </div>
        </div>
      </div>
    </>
  );
}

function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}
