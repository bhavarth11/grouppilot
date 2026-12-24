"use client";

import { useRouter } from "next/navigation";
import { BookOpen, Compass, MousePointer2, RotateCcw, X } from "lucide-react";
import { useTour } from "@/components/tour/TourProvider";
import { STEPS } from "@/components/tour/steps";
import { Logo } from "@/components/shell/Sidebar";

/** First-visit welcome: what this is, how long you have, and what is real versus simulated. */
export function StartHere() {
  const tour = useTour();
  const router = useRouter();
  if (!tour.startOpen) return null;
  const close = () => {
    tour.closeStart();
    localStorage.setItem("gp-tour-v1", JSON.stringify({ active: tour.active, index: tour.index }));
  };
  return (
    <div className="fixed inset-0 z-[90] grid place-items-center bg-slate-900/40 p-4 backdrop-blur-[3px]" onClick={close}>
      <div className="w-[600px] max-w-full animate-pop overflow-hidden rounded-2xl bg-white shadow-pop" onClick={(e) => e.stopPropagation()}>
        <div className="relative bg-gradient-to-br from-indigo-600 via-indigo-600 to-violet-600 px-7 pb-6 pt-6 text-white">
          <div className="absolute inset-0 opacity-20 [background-image:radial-gradient(circle_at_80%_0%,white_0,transparent_45%)]" />
          <button onClick={close} className="absolute right-4 top-4 rounded-md p-1 text-white/70 hover:bg-white/10 hover:text-white" aria-label="Close">
            <X className="h-4 w-4" />
          </button>
          <div className="relative flex items-center gap-2.5">
            <Logo className="bg-white/15 from-white/20 to-white/5" />
            <span className="text-[13px] font-medium text-white/80">GroupPilot · working prototype for TBO VoyageHack 4.0</span>
          </div>
          <h2 className="relative mt-4 text-[22px] font-semibold leading-tight tracking-tight">
            When a booked group trip changes, fix it with one safe approval.
          </h2>
          <p className="relative mt-2 text-[14px] leading-relaxed text-white/85">
            Clients move dates and swap hotels after booking. The copilot asks TBO what each change costs, compares the options and
            lines up one change. Nothing is booked or cancelled until an agent approves it.
          </p>
        </div>
        <div className="px-7 py-5">
          <div className="text-[13px] font-semibold">How long do you have?</div>
          <div className="mt-3 space-y-2.5">
            <Option
              icon={<Compass className="h-4.5 w-4.5" />}
              title="Take the guided demo · about 3 minutes"
              body={`${STEPS.length} short steps through the real app: book a 28-person offsite, then the client moves the dates. See what each option costs and approve one. Press → to move on, or click along yourself.`}
              primary
              onClick={() => tour.start(0)}
            />
            <Option
              icon={<BookOpen className="h-4.5 w-4.5" />}
              title="Read it in 30 seconds"
              body="The problem, what GroupPilot does, and what makes it safe, on one page."
              onClick={() => {
                close();
                router.push("/how-it-works");
              }}
            />
            <Option
              icon={<MousePointer2 className="h-4.5 w-4.5" />}
              title="Explore on your own"
              body="Start at the desk. The “What if…?” menu replays the hard cases: a failure mid-booking, a timeout, an airline cancelling a flight."
              onClick={close}
            />
          </div>
          <div className="mt-5 grid grid-cols-2 gap-3 rounded-xl bg-slate-50 p-3.5 text-[12.5px] leading-relaxed text-ink-2 ring-1 ring-inset ring-line-2">
            <div>
              <span className="font-semibold text-emerald-700">Real: </span>
              planning, pricing maths, who-pays splits, the approval token, booking with rollback, and every call to TBO&apos;s API paths.
            </div>
            <div>
              <span className="font-semibold text-amber-700">Simulated: </span>
              TBO itself (a mock with TBO&apos;s paths, fields and limits), payments on guest links, and the date (20 Dec 2026).
            </div>
          </div>
          <div className="mt-4 flex items-center justify-between border-t border-line-2 pt-4">
            <button onClick={() => tour.reset().then(close)} className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[12.5px] font-medium text-ink-2 ring-1 ring-line hover:bg-slate-50">
              <RotateCcw className="h-3.5 w-3.5" /> Start from a fresh demo
            </button>
            <button onClick={close} className="text-[13px] font-medium text-muted hover:text-ink">
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function Option({ icon, title, body, primary, onClick }: { icon: React.ReactNode; title: string; body: string; primary?: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className={`flex w-full items-start gap-3 rounded-xl border px-4 py-3 text-left transition-colors ${
        primary ? "border-brand/40 bg-brand-50/60 hover:bg-brand-50" : "border-line hover:bg-slate-50"
      }`}
    >
      <span className={`mt-0.5 ${primary ? "text-brand" : "text-slate-500"}`}>{icon}</span>
      <span>
        <span className="block text-[13.5px] font-semibold">{title}</span>
        <span className="mt-0.5 block text-[12.5px] leading-snug text-muted">{body}</span>
      </span>
    </button>
  );
}
