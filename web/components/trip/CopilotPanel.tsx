"use client";

import { ArrowUp, Check, ChevronDown, CircleAlert, Loader2, Sparkles, X } from "lucide-react";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import type { ChatMessage, Step } from "@/lib/api";
import { cx } from "@/components/ui";

export type LiveTurn = { text: string; steps: Step[]; running: string | null; notes: string[]; started: number };
type Chat = { mode: string; messages: (ChatMessage & { at?: string })[]; steps: Step[] };

/** The copilot: a chat that shows its work. Every reply ends with what to do next. */
export function CopilotPanel({
  chat,
  live,
  busy,
  note,
  suggestions,
  onSend,
  onDismissNote,
}: {
  chat: Chat | null;
  live: LiveTurn | null;
  busy: boolean;
  note: string | null;
  suggestions: { text: string; tour?: string }[];
  onSend: (text: string) => void;
  onDismissNote: () => void;
}) {
  const [text, setText] = useState("");
  const scroller = useRef<HTMLDivElement>(null);
  const turns = groupSteps(chat?.steps ?? []);

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [chat?.messages.length, live?.steps.length, live?.running]);

  let userIdx = -1;
  return (
    <section data-tour="copilot" className="flex h-full min-h-0 flex-col rounded-xl border border-line bg-white shadow-card">
      <header className="flex items-center gap-2.5 border-b border-line-2 px-4 py-3">
        <span className="grid h-7 w-7 place-items-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 text-white">
          <Sparkles className="h-3.5 w-3.5" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[13.5px] font-semibold">Copilot</div>
          <div className="text-[11.5px] text-muted">Reads and proposes. You approve.</div>
        </div>
        <span className={cx("rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset", chat?.mode === "live" ? "bg-emerald-50 text-emerald-700 ring-emerald-200" : "bg-slate-100 text-slate-600 ring-slate-200")}>
          {chat?.mode === "live" ? "Claude Opus 5.5" : "Scripted demo"}
        </span>
      </header>

      <div ref={scroller} className="scroll-thin min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {chat && chat.messages.length === 0 && !live && (
          <div className="rounded-xl border border-dashed border-line px-4 py-6 text-center text-[12.5px] text-muted">
            Ask for a plan in plain words. The copilot searches TBO, prices the trip and explains its picks.
          </div>
        )}
        {chat?.messages.map((m, i) => {
          if (m.role === "user") userIdx += 1;
          const steps = m.role === "user" ? turns[userIdx] : undefined;
          return (
            <Fragment key={i}>
              {m.role === "user" ? <UserBubble text={m.text} /> : <AssistantMessage text={m.text} />}
              {steps && steps.length > 0 && <WorkBox steps={steps} done />}
            </Fragment>
          );
        })}
        {live && (
          <>
            <UserBubble text={live.text} />
            <WorkBox steps={live.steps} running={live.running} notes={live.notes} />
          </>
        )}
      </div>

      {note && (
        <div className="mx-4 mb-2 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-[12px] text-amber-900 ring-1 ring-inset ring-amber-200">
          <CircleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span className="flex-1">{note}</span>
          <button onClick={onDismissNote} className="text-amber-700"><X className="h-3.5 w-3.5" /></button>
        </div>
      )}

      <div className="border-t border-line-2 p-3">
        {suggestions.length > 0 && (
          <div className="mb-2.5 flex flex-wrap gap-1.5">
            {suggestions.map((s) => (
              <button
                key={s.text}
                data-tour={s.tour}
                disabled={busy}
                onClick={() => onSend(s.text)}
                className="rounded-full border border-brand-100 bg-brand-50/60 px-2.5 py-1 text-[12px] font-medium text-brand-600 transition-colors hover:bg-brand-50 disabled:opacity-50"
              >
                {s.text}
              </button>
            ))}
          </div>
        )}
        <div className="flex items-end gap-2 rounded-xl border border-line bg-white px-3 py-2 shadow-card focus-within:border-brand/50 focus-within:ring-4 focus-within:ring-brand-100">
          <textarea
            value={text}
            rows={1}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                if (text.trim() && !busy) {
                  onSend(text);
                  setText("");
                }
              }
            }}
            placeholder="Ask the copilot to plan, change or book…"
            className="max-h-32 min-h-[22px] flex-1 resize-none bg-transparent text-[13.5px] outline-none placeholder:text-faint"
          />
          <button
            disabled={busy || !text.trim()}
            onClick={() => {
              onSend(text);
              setText("");
            }}
            className="grid h-7 w-7 place-items-center rounded-lg bg-brand text-white transition-colors hover:bg-brand-600 disabled:bg-slate-200 disabled:text-slate-400"
            aria-label="Send"
          >
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ArrowUp className="h-3.5 w-3.5" />}
          </button>
        </div>
        <div className="mt-1.5 px-1 text-[11px] text-faint">Nothing is booked until you approve it in GroupPilot.</div>
      </div>
    </section>
  );
}

function UserBubble({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-slate-900 px-3.5 py-2 text-[13px] leading-relaxed text-white">{text}</div>
    </div>
  );
}

/** "Working on your request…" with each tool call as it runs, collapsing to "Done" afterwards. */
function WorkBox({ steps, running, notes, done }: { steps: Step[]; running?: string | null; notes?: string[]; done?: boolean }) {
  const [open, setOpen] = useState(!done);
  useEffect(() => setOpen(!done), [done]);
  const failed = steps.filter((s) => !s.ok).length;
  const searches = steps.filter((s) => s.tool.startsWith("search_")).length;
  return (
    <div className={cx("rounded-xl border px-3 py-2 text-[12.5px]", done ? "border-line-2 bg-slate-50/70" : "border-brand-100 bg-brand-50/40")}>
      <button onClick={() => setOpen(!open)} className="flex w-full items-center gap-2 text-left">
        {done ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Loader2 className="h-3.5 w-3.5 animate-spin text-brand" />}
        <span className="font-medium text-ink-2">
          {done ? `Done · ${steps.length} step${steps.length === 1 ? "" : "s"}${searches ? ` · ${searches} TBO search${searches === 1 ? "" : "es"}` : ""}${failed ? ` · ${failed} failed` : ""}` : "Working on your request…"}
        </span>
        <ChevronDown className={cx("ml-auto h-3.5 w-3.5 text-faint transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <ul className="mt-1.5 space-y-1 border-t border-line-2 pt-1.5">
          {notes?.map((n, i) => (
            <li key={`n${i}`} className="text-ink-2">{n}</li>
          ))}
          {steps.map((s, i) => (
            <li key={i} className={cx("flex items-start gap-1.5 leading-snug", s.ok ? "text-muted" : "text-rose-700")}>
              <span className="mt-px">{s.ok ? "✓" : "✗"}</span>
              <span>{s.summary}</span>
            </li>
          ))}
          {running && (
            <li className="flex items-center gap-1.5 text-brand">
              <span className="h-1.5 w-1.5 animate-pulse-soft rounded-full bg-brand" />
              <span className="animate-pulse-soft">{running}…</span>
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

/** Replies come as short paragraphs and "- " lists; show the first line as the headline. */
function AssistantMessage({ text }: { text: string }) {
  const paras = text.trim().split(/\n\s*\n/);
  return (
    <div className="flex gap-2.5">
      <span className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-md bg-brand-50 text-brand"><Sparkles className="h-3 w-3" /></span>
      <div className="min-w-0 flex-1 space-y-2 text-[13px] leading-relaxed text-ink-2">
        {paras.map((p, i) => {
          const lines = p.split("\n");
          const bullets = lines.filter((l) => l.trim().startsWith("- "));
          const head = lines.filter((l) => !l.trim().startsWith("- "));
          return (
            <div key={i}>
              {head.map((l, j) => (
                <p key={j}>{i === 0 && j === 0 ? lead(l) : rich(l)}</p>
              ))}
              {bullets.length > 0 && (
                <ul className="mt-1 space-y-1">
                  {bullets.map((b, j) => (
                    <li key={j} className="flex gap-2"><span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-slate-400" /><span>{rich(b.trim().slice(2))}</span></li>
                  ))}
                </ul>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function lead(line: string): ReactNode {
  // Bold the opening sentence only, so a long reply still has a clear headline.
  const m = line.match(/^(.+?[.!?])\s+(.+)$/);
  if (!m || line.includes("**")) return rich(line);
  return (<><span className="font-semibold text-ink">{m[1]}</span> {rich(m[2])}</>);
}

function rich(line: string): ReactNode {
  // **bold** from the live model; "BOM (12):" style labels from the scripted one.
  const label = line.match(/^([A-Z]{3} \(\d+\)|Everyone|Who pays|Watch out):\s*(.*)$/);
  if (label) return (<><span className="font-semibold text-ink">{label[1]}:</span> {bold(label[2])}</>);
  return bold(line);
}

function bold(s: string): ReactNode {
  const parts = s.split(/\*\*(.+?)\*\*/g);
  return parts.map((p, i) => (i % 2 ? <strong key={i} className="font-semibold text-ink">{p}</strong> : <Fragment key={i}>{p}</Fragment>));
}

function groupSteps(steps: Step[]): Step[][] {
  const out: Step[][] = [];
  let last: string | undefined;
  for (const s of steps) {
    if (s.turn_id !== last || out.length === 0) {
      out.push([]);
      last = s.turn_id;
    }
    out[out.length - 1].push(s);
  }
  return out;
}
