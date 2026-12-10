"use client";

import { usePathname } from "next/navigation";
import { ArrowLeft, ArrowRight, Loader2, MousePointerClick, X } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useTour } from "@/components/tour/TourProvider";
import { Button, Kbd } from "@/components/ui";

type Box = { top: number; left: number; width: number; height: number };
type Geometry = { hole: Box | null; top: number; left: number };

const W = 360;
const PAD = 6; // spotlight padding around the target
const GAP = 16; // between the spotlight and the card
const EDGE = 12; // from the viewport edges
const SETTLE_FRAMES = 2; // the target must hold still this many frames before the spotlight moves to it
const SETTLE_MAX_MS = 900; // ...or this long, whichever comes first
const MISSING_MS = 1500; // show the card on its own if the target hasn't appeared by then

/**
 * The spotlight on the step's element and the card beside it. Clicks pass through to the page.
 *
 * Steady by design: on a step change the page jumps (never smooth-scrolls) to the target, the spotlight waits until
 * the target has stopped moving (a drawer sliding in, data arriving), then glides there once while the card fades
 * in at its final place (no slide). After that it tracks the target frame by frame with no easing, so nothing chases anything.
 */
export function CoachMark() {
  const tour = useTour();
  const path = usePathname();
  const step = tour.step;
  const card = useRef<HTMLDivElement>(null);
  const [geo, setGeo] = useState<Geometry | null>(null);
  const [placing, setPlacing] = useState(true);
  const [glide, setGlide] = useState(false);
  const [hidden, setHidden] = useState(false);
  const onPage = !!step && path === step.route;

  useEffect(() => setHidden(false), [tour.index]);

  useLayoutEffect(() => {
    if (!step || !onPage || hidden) {
      setGeo(null);
      return;
    }
    const node = card.current;
    let el: HTMLElement | null = null;
    let scrolledTo: HTMLElement | null = null;
    let settled = false;
    let stable = 0;
    let last: Box | null = null;
    let since = performance.now();
    let frame = 0;
    let glideTimer = 0;
    setPlacing(true);

    const resize = new ResizeObserver(schedule);
    if (node) resize.observe(node);
    const mutations = new MutationObserver(schedule);
    mutations.observe(document.body, { childList: true, subtree: true });

    function place(hole: Box | null) {
      const cardH = node?.getBoundingClientRect().height ?? 220;
      const chrome = chromeBottom();
      const next = layout(hole, { w: window.innerWidth, h: window.innerHeight }, cardH, chrome, drawerLeft(el));
      setGeo((p) => {
        if (!p) return next;
        // Only the card's own height changed (a hint appeared or went): keep it where the eye already is.
        const holeSame = p.hole === next.hole || (!!p.hole && !!next.hole && sameBox(p.hole, next.hole));
        if (holeSame && p.left === next.left && p.top >= chrome + 8 && p.top + cardH <= window.innerHeight - EDGE) next.top = p.top;
        return same(p, next) ? p : next;
      });
    }

    function measure() {
      frame = 0;
      const found = document.querySelector<HTMLElement>(`[data-tour="${step!.target}"]`);
      if (found !== el) {
        el?.removeAttribute("data-tour-active");
        if (el) resize.unobserve(el);
        el = found;
        if (el) {
          el.setAttribute("data-tour-active", "true");
          resize.observe(el);
        }
        settled = false;
        stable = 0;
        last = null;
        since = performance.now();
      }
      if (!el) {
        if (!settled && performance.now() - since > MISSING_MS) {
          settled = true;
          place(null);
          setPlacing(false);
        }
        if (!settled) frame = requestAnimationFrame(measure);
        return;
      }
      if (scrolledTo !== el) {
        scrolledTo = el;
        bringIntoView(el, chromeBottom());
      }
      const box = padded(el.getBoundingClientRect());
      if (!settled) {
        stable = last && sameBox(last, box) ? stable + 1 : 0;
        last = box;
        if (stable < SETTLE_FRAMES && performance.now() - since < SETTLE_MAX_MS) {
          frame = requestAnimationFrame(measure);
          return;
        }
        settled = true;
        // One deliberate move from the last step's spotlight to this one, then no easing while tracking.
        setGlide(true);
        window.clearTimeout(glideTimer);
        glideTimer = window.setTimeout(() => setGlide(false), 280);
        place(box);
        setPlacing(false);
        return;
      }
      place(box);
    }

    function schedule() {
      if (!settled || frame) return; // while settling, the frame loop is already running
      frame = requestAnimationFrame(measure);
    }

    window.addEventListener("scroll", schedule, true);
    window.addEventListener("resize", schedule);
    document.addEventListener("transitionend", schedule, true);
    document.addEventListener("animationend", schedule, true);
    measure();
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(glideTimer);
      resize.disconnect();
      mutations.disconnect();
      window.removeEventListener("scroll", schedule, true);
      window.removeEventListener("resize", schedule);
      document.removeEventListener("transitionend", schedule, true);
      document.removeEventListener("animationend", schedule, true);
      el?.removeAttribute("data-tour-active");
    };
  }, [step, onPage, hidden]);

  if (!step || hidden || !onPage) return null;

  const hole = geo?.hole;
  const ease = "cubic-bezier(0.2, 0.8, 0.2, 1)";
  return (
    <>
      {hole && (
        <div
          data-tour-hole
          aria-hidden
          className="pointer-events-none fixed z-[60] rounded-[12px] motion-reduce:!transition-none"
          style={{
            top: hole.top,
            left: hole.left,
            width: hole.width,
            height: hole.height,
            boxShadow: "0 0 0 9999px rgba(15,23,42,0.28), 0 0 0 2px rgba(79,70,229,0.55)",
            transition: glide ? `top 240ms ${ease}, left 240ms ${ease}, width 240ms ${ease}, height 240ms ${ease}` : "none",
          }}
        />
      )}
      <div
        ref={card}
        data-tour-card
        role="dialog"
        aria-label={`Guided demo, step ${tour.index + 1} of ${tour.total}`}
        className="fixed z-[70] rounded-2xl border border-line bg-white p-5 shadow-pop motion-reduce:!transition-none"
        style={{
          width: W,
          top: geo?.top ?? EDGE,
          left: geo?.left ?? EDGE,
          opacity: placing || !geo ? 0 : 1,
          pointerEvents: placing || !geo ? "none" : undefined,
          transition: placing ? "none" : `opacity 160ms ${ease}`,
        }}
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

// --- geometry --------------------------------------------------------------------------------------------

function padded(r: DOMRect): Box {
  return { top: Math.round(r.top - PAD), left: Math.round(r.left - PAD), width: Math.round(r.width + PAD * 2), height: Math.round(r.height + PAD * 2) };
}

const sameBox = (a: Box, b: Box) => a.top === b.top && a.left === b.left && a.width === b.width && a.height === b.height;

function same(a: Geometry, b: Geometry) {
  return a.top === b.top && a.left === b.left && (a.hole === b.hole || (!!a.hole && !!b.hole && sameBox(a.hole, b.hole)));
}

/** Bottom edge of the sticky top bar and guide bar: nothing should be spotlit underneath them. */
function chromeBottom(): number {
  let bottom = 0;
  document.querySelectorAll<HTMLElement>("[data-tour-chrome]").forEach((n) => {
    bottom = Math.max(bottom, n.getBoundingClientRect().bottom);
  });
  return bottom || 56;
}

/** Inside the review drawer, the card sits beside the drawer instead of covering it. */
function drawerLeft(el: HTMLElement | null): number | null {
  return el?.closest("[data-drawer]")?.getBoundingClientRect().left ?? null;
}

/** Jump (never smooth-scroll) so the whole target is in view below the sticky bars. Leaves it alone if it already is. */
function bringIntoView(el: HTMLElement, top: number) {
  const r = el.getBoundingClientRect();
  const lo = top + 16;
  const hi = window.innerHeight - 16;
  if (r.top >= lo && r.bottom <= hi) return;
  const scroller = scrollParent(el);
  if (scroller) {
    el.scrollIntoView({ block: r.height <= scroller.clientHeight - 32 ? "center" : "start", behavior: "instant" });
    return;
  }
  const room = hi - lo;
  const y = window.scrollY + r.top - lo - (r.height <= room ? (room - r.height) / 2 : 0);
  window.scrollTo({ top: Math.max(0, Math.round(y)), behavior: "instant" });
}

function scrollParent(el: HTMLElement): HTMLElement | null {
  for (let n = el.parentElement; n && n !== document.body; n = n.parentElement) {
    const { overflowY } = getComputedStyle(n);
    if ((overflowY === "auto" || overflowY === "scroll") && n.scrollHeight > n.clientHeight) return n;
  }
  return null;
}

/** Card beside the drawer, else to the right, left, below or above the spotlight, else centred. */
function layout(hole: Box | null, vp: { w: number; h: number }, cardH: number, chrome: number, drawer: number | null): Geometry {
  const minTop = chrome + 8;
  const maxTop = Math.max(minTop, vp.h - cardH - EDGE);
  if (!hole) return { hole: null, top: clamp(vp.h / 2 - cardH / 2, minTop, maxTop), left: Math.round(vp.w / 2 - W / 2) };
  const midY = clamp(Math.round(hole.top + hole.height / 2 - cardH / 2), minTop, maxTop);
  const midX = clamp(Math.round(hole.left + hole.width / 2 - W / 2), EDGE, vp.w - W - EDGE);
  const right = hole.left + hole.width + GAP;
  const left = hole.left - GAP - W;
  if (drawer !== null && drawer - 24 - W > EDGE) return { hole, top: midY, left: drawer - 24 - W };
  if (right + W < vp.w - EDGE) return { hole, top: midY, left: right };
  if (left > EDGE) return { hole, top: midY, left };
  if (hole.top + hole.height + GAP + cardH < vp.h - EDGE) return { hole, top: hole.top + hole.height + GAP, left: midX };
  return { hole, top: clamp(hole.top - GAP - cardH, minTop, maxTop), left: midX };
}

function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}
