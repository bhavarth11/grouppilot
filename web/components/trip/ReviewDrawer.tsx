"use client";

import { ArrowRight, Check, CircleCheck, CircleX, FileSignature, Loader2, Lock, RotateCcw, ShieldCheck, Undo2, X } from "lucide-react";
import { useEffect } from "react";
import type { Preview, Progress } from "@/lib/api";
import { changeCopy, net, netText, refundLessCharges } from "@/lib/change";
import { day, inr, tidy } from "@/lib/format";
import { Badge, Button, Callout, cx, Meter, RuleChip } from "@/components/ui";

/** The one place a person approves a change: every step, every check, and what the approval signs. */
export function ReviewDrawer({
  open,
  preview,
  progress,
  busy,
  version,
  banner,
  onClose,
  onApprove,
}: {
  open: boolean;
  preview: Preview | null;
  progress: Progress | null;
  busy: boolean;
  version: number;
  banner?: string | null;
  onClose: () => void;
  onApprove: () => void;
}) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && open && !busy && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, busy, onClose]);

  if (!open || !preview) return null;
  const d = preview.diff;
  const rebook = d.summary.toLowerCase().includes("rebook");
  // A change to a booked trip refunds as well as charges, so what matters is the net.
  const copy = changeCopy(d.kind);
  const due = net(d);
  const firstFinal = d.ops.findIndex((o) => !o.reversible);
  const checks = [...preview.checks.map((c) => ({ ...c, kind: "check" })), ...preview.policy.map((c) => ({ ...c, kind: "policy" }))];

  return (
    <div className="fixed inset-0 z-[55]">
      <div className="absolute inset-0 animate-fade-in bg-slate-900/25" onClick={() => !busy && onClose()} />
      <aside data-drawer className="absolute inset-y-0 right-0 flex w-[620px] max-w-full animate-slide-in flex-col bg-white shadow-drawer">
        <header className="flex items-start gap-3 border-b border-line px-6 py-4">
          <span className="mt-0.5 grid h-9 w-9 place-items-center rounded-lg bg-amber-50 text-amber-600"><FileSignature className="h-4.5 w-4.5" /></span>
          <div className="min-w-0 flex-1">
            <div className="text-[16px] font-semibold tracking-tight">{progress ? (copy?.running ?? "Booking on TBO") : copy ? copy.review : rebook ? "Review the rebooking" : "Review the booking"}</div>
            <div className="mt-0.5 text-[12.5px] text-muted">
              {tidy(d.summary)} · <span className="font-mono text-[11.5px]">{d.change_id}</span>
            </div>
          </div>
          <button onClick={onClose} disabled={busy} className="rounded-md p-1.5 text-faint hover:bg-slate-100 hover:text-ink disabled:opacity-40" aria-label="Close">
            <X className="h-4 w-4" />
          </button>
        </header>

        <div className="scroll-thin flex-1 overflow-y-auto px-6 py-5">
          {banner && <div className="mb-4"><Callout tone="amber" title="What-if armed">{banner}</Callout></div>}
          {progress ? (
            <Execution progress={progress} />
          ) : (
            <>
              <div className="grid grid-cols-3 gap-3">
                {copy ? (
                  <>
                    <Figure label={due < 0 ? "Comes back" : "Net to pay"} value={inr(Math.abs(due))} strong />
                    <Figure label={d.kind === "move_trip" ? "New trip and charges" : "Charges"} value={inr(d.total_charge_paise)} />
                    <Figure label={refundLessCharges(d.kind) ? "Refund before charges" : "Refunds to payers"} value={inr(d.total_refund_paise)} />
                  </>
                ) : (
                  <>
                    <Figure label="You approve" value={inr(d.total_charge_paise)} strong />
                    <Figure label={d.total_refund_paise ? "Refunds to payers" : "Steps"} value={d.total_refund_paise ? inr(d.total_refund_paise) : String(d.ops.length)} />
                    <Figure label="Undo-able steps" value={`${d.ops.filter((o) => o.reversible).length} of ${d.ops.length}`} />
                  </>
                )}
              </div>

              {(d.before.length > 0 || d.after.length > 0) && (
                <Section title="What changes">
                  <div className="overflow-hidden rounded-xl border border-line">
                    {collapse(d.before).map(([x, n], i) => (
                      <div key={`b${i}`} className="flex gap-2.5 border-b border-line-2 bg-rose-50/40 px-3.5 py-2 text-[12.5px] text-ink-2">
                        <span className="font-mono text-rose-500">−</span><span className="flex-1 line-through decoration-rose-300">{x}</span>
                        {n > 1 && <span className="tnum text-[11.5px] font-medium text-rose-600">× {n}</span>}
                      </div>
                    ))}
                    {collapse(d.after).map(([x, n], i) => (
                      <div key={`a${i}`} className="flex gap-2.5 border-b border-line-2 bg-emerald-50/40 px-3.5 py-2 text-[12.5px] text-ink last:border-0">
                        <span className="font-mono text-emerald-600">+</span><span className="flex-1">{x}</span>
                        {n > 1 && <span className="tnum text-[11.5px] font-medium text-emerald-700">× {n}</span>}
                      </div>
                    ))}
                  </div>
                </Section>
              )}

              <Section title="Order of operations" sub={copy ? copy.order : "Reversible steps run first. If any step fails, everything before it is undone."}>
                <ol className="space-y-1">
                  {d.ops.map((o, i) => (
                    <li key={o.seq}>
                      {i === 0 && o.reversible && firstFinal !== 0 && <Divider icon={<Undo2 className="h-3 w-3" />} text="Can be undone: holds and price checks" />}
                      {i === firstFinal && <Divider icon={<Lock className="h-3 w-3" />} text={firstFinal === 0 ? "Can't be undone once it runs" : "Can't be undone: runs last, only if everything above worked"} tone="amber" />}
                      <div className="flex items-start gap-3 rounded-lg px-2 py-1.5 text-[12.5px] hover:bg-slate-50">
                        <span className="tnum mt-px w-5 shrink-0 text-right text-faint">{o.seq}</span>
                        <span className="flex-1 text-ink-2">{o.params.label ?? o.op}</span>
                        {!o.reversible && <RuleChip>Final</RuleChip>}
                      </div>
                    </li>
                  ))}
                </ol>
              </Section>

              <Section title="Checks before booking">
                <ul className="grid gap-1.5">
                  {checks.map((c) => (
                    <li key={c.name} className="flex items-center gap-2.5 rounded-lg border border-line-2 px-3 py-2 text-[12.5px]">
                      {c.ok ? <CircleCheck className="h-4 w-4 text-emerald-600" /> : <CircleX className="h-4 w-4 text-rose-600" />}
                      <span className="flex-1">{c.detail}</span>
                      {c.kind === "policy" && <RuleChip>Policy</RuleChip>}
                    </li>
                  ))}
                </ul>
              </Section>

              {d.deadlines.length > 0 && (
                <Section title="Deadlines after booking">
                  {d.deadlines.map((x) => (
                    <div key={`${x.what}${x.at}`} className="flex items-center justify-between text-[12.5px]">
                      <span className="text-ink-2">{x.what}</span>
                      <Badge tone="green">{day(x.at, { day: "numeric", month: "short", year: "numeric" })}</Badge>
                    </div>
                  ))}
                </Section>
              )}

              <div className="mt-6 rounded-xl bg-slate-900 p-4 text-[12.5px] leading-relaxed text-slate-300">
                <div className="flex items-center gap-2 font-semibold text-white"><ShieldCheck className="h-4 w-4 text-emerald-400" /> What your approval signs</div>
                <div className="mt-1.5">
                  Exactly these <b className="text-white">{d.ops.length} steps</b>, a total of <b className="text-white">{inr(d.total_charge_paise)}</b>{copy && d.total_refund_paise > 0 && <> less <b className="text-white">{inr(d.total_refund_paise)}</b> in refunds</>}, on trip version{" "}
                  <b className="text-white">{version}</b>. The signed token expires in 15 minutes. If a price moves at TBO or anyone edits the trip, it stops working and the change comes back for approval.
                </div>
              </div>
            </>
          )}
        </div>

        {!progress && (
          <footer className="flex items-center gap-3 border-t border-line bg-white px-6 py-4">
            <span className="text-[12px] text-muted">{preview.can_approve ? "Ready to approve" : "Can't be approved: a check failed"}</span>
            <div className="ml-auto flex gap-2">
              <Button onClick={onClose} disabled={busy}>Not now</Button>
              <Button variant="primary" size="lg" data-tour="approve-button" onClick={onApprove} disabled={busy || !preview.can_approve}>
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                {copy ? `${copy.approve}${netText(d)}` : `Approve and book ${inr(d.total_charge_paise)}`}
              </Button>
            </div>
          </footer>
        )}
        {progress?.finished && (
          <footer className="flex items-center justify-end gap-2 border-t border-line px-6 py-4">
            <Button variant="primary" onClick={onClose}>Done <ArrowRight className="h-3.5 w-3.5" /></Button>
          </footer>
        )}
      </aside>
    </div>
  );
}

function Execution({ progress }: { progress: Progress }) {
  const done = progress.counts.done ?? 0;
  const undone = progress.counts.compensated ?? 0;
  const failed = progress.steps.find((s) => s.status === "failed");
  const ok = progress.finished && progress.status === "done";
  const rolled = progress.status.includes("rolled");
  const copy = changeCopy(progress.kind);
  const byHand = progress.steps.filter((s) => s.status === "failed");
  return (
    <div data-tour="exec-timeline">
      {ok && (
        <Callout tone="green" icon={<CircleCheck className="h-4 w-4" />} title={`${copy?.done ?? "Booked"}. ${done} of ${progress.steps.length} steps done.`}>
          {copy
            ? progress.kind === "modify"
              ? "The airline decides each request and sets any fee. Every call is in the audit log."
              : refundLessCharges(progress.kind)
              ? `${inr(progress.total_refund_paise)} refund less ${inr(progress.total_charge_paise)} in charges${netText(progress)}. Every call is in the audit log.`
              : `${inr(progress.total_refund_paise)} refunded and ${inr(progress.total_charge_paise)} charged to the payers below. Every call is in the audit log.`
            : `${inr(progress.total_charge_paise)} charged to the payers below. Every call is in the audit log.`}
        </Callout>
      )}
      {ok && byHand.length > 0 && (
        <div className="mt-3">
          <Callout tone="amber" icon={<CircleX className="h-4 w-4" />} title={`${byHand.length} old booking${byHand.length === 1 ? "" : "s"} still to cancel by hand`}>
            TBO wouldn&apos;t cancel {byHand.map((s) => s.label.replace(/^Cancel (the )?/, "")).join("; ")}. {progress.kind === "move_trip" && "The new trip is safe. "}Hold that refund until it is cancelled.
          </Callout>
        </div>
      )}
      {progress.finished && progress.status === "failed" && (
        <Callout tone="red" icon={<CircleX className="h-4 w-4" />} title="Stopped partway: this needs you">
          Step {failed?.seq} ({failed?.label}) failed. What could be undone was undone. Tickets already issued are kept and marked below, because undoing them costs a cancellation charge.{progress.kind === "move_trip" ? " None of the old bookings were cancelled." : ""}
        </Callout>
      )}
      {rolled && (
        <Callout tone="red" icon={<RotateCcw className="h-4 w-4" />} title="TBO failed, so everything was undone">
          Step {failed?.seq} ({failed?.label}) failed. The {undone} step{undone === 1 ? "" : "s"} done before it {undone === 1 ? "was" : "were"} undone in reverse order. Nobody was charged.
        </Callout>
      )}
      {!progress.finished && (
        <div className="rounded-xl border border-line px-4 py-3">
          <div className="flex items-center gap-2 text-[13px] font-medium">
            <Loader2 className="h-4 w-4 animate-spin text-brand" /> Running step {Math.min(progress.steps.length, done + 1)} of {progress.steps.length}
            <span className="tnum ml-auto text-muted">{Math.round((done / progress.steps.length) * 100)}%</span>
          </div>
          <Meter value={done} max={progress.steps.length} className="mt-2.5 h-2" />
        </div>
      )}

      <ol className="mt-4 space-y-0.5">
        {progress.steps.map((s) => (
          <li key={s.seq} className={cx("flex items-center gap-3 rounded-lg px-2 py-1.5 text-[12.5px] transition-colors", s.status === "running" && "bg-brand-50", s.status === "failed" && "bg-rose-50")}>
            <StatusIcon status={s.status} />
            <span className={cx("flex-1", s.status === "pending" ? "text-faint" : s.status === "compensated" ? "text-amber-800 line-through decoration-amber-300" : "text-ink-2")}>{s.label}</span>
            {s.attempts > 1 && <span className="text-[11px] text-muted">{s.attempts} tries</span>}
            {s.status === "compensated" && <Badge tone="amber">undone</Badge>}
            {!s.reversible && s.status === "pending" && <RuleChip>Final</RuleChip>}
          </li>
        ))}
      </ol>

      {progress.finished && progress.ledger.length > 0 && (
        <div className="mt-5">
          <div className="mb-2 text-[12px] font-semibold uppercase tracking-wider text-faint">Ledger</div>
          <div className="overflow-hidden rounded-xl border border-line">
            {summarise(progress.ledger).map((l) => (
              <div key={l.k} className="flex items-center justify-between border-b border-line-2 px-3.5 py-2 text-[12.5px] last:border-0">
                <span className="text-ink-2">{l.k}</span>
                <span className={cx("tnum font-medium", l.amount < 0 && "text-emerald-700")}>{inr(l.amount)}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function summarise(ledger: Progress["ledger"]) {
  const m = new Map<string, number>();
  for (const l of ledger) {
    const k = `${l.payer_id.replace(/^[a-z]+_pay_/, "").replace(/^h\d+$/, (x) => `Household ${x.slice(1)}`)} · ${l.kind.replace("_", " ")}`;
    m.set(k, (m.get(k) ?? 0) + l.amount_paise);
  }
  return [...m.entries()].map(([k, amount]) => ({ k: k.charAt(0).toUpperCase() + k.slice(1), amount }));
}

function StatusIcon({ status }: { status: string }) {
  if (status === "done") return <span className="grid h-5 w-5 place-items-center rounded-full bg-emerald-500 text-white"><Check className="h-3 w-3" strokeWidth={3} /></span>;
  if (status === "running") return <Loader2 className="h-5 w-5 animate-spin text-brand" />;
  if (status === "failed") return <span className="grid h-5 w-5 place-items-center rounded-full bg-rose-500 text-white"><X className="h-3 w-3" strokeWidth={3} /></span>;
  if (status === "compensated") return <span className="grid h-5 w-5 place-items-center rounded-full bg-amber-400 text-white"><Undo2 className="h-3 w-3" strokeWidth={3} /></span>;
  return <span className="h-5 w-5 rounded-full border-2 border-dashed border-slate-300" />;
}

function Figure({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className={cx("rounded-xl border px-3.5 py-3", strong ? "border-brand-100 bg-brand-50/50" : "border-line")}>
      <div className="text-[11.5px] font-medium text-muted">{label}</div>
      <div className={cx("tnum mt-0.5 font-semibold tracking-tight", strong ? "text-[20px] text-ink" : "text-[18px]")}>{value}</div>
    </div>
  );
}

function Section({ title, sub, children }: { title: string; sub?: string; children: React.ReactNode }) {
  return (
    <section className="mt-6">
      <div className="mb-2.5">
        <div className="text-[13px] font-semibold">{title}</div>
        {sub && <div className="text-[12px] text-muted">{sub}</div>}
      </div>
      {children}
    </section>
  );
}

function Divider({ icon, text, tone }: { icon: React.ReactNode; text: string; tone?: "amber" }) {
  return (
    <div className={cx("mb-1 mt-2 flex items-center gap-1.5 px-2 text-[11px] font-semibold uppercase tracking-wider", tone === "amber" ? "text-amber-700" : "text-emerald-700")}>
      {icon} {text}
    </div>
  );
}

/** Fold repeated diff lines ("1 x Tempo Traveller…" four times) into one line with a count. */
function collapse(lines: string[]): [string, number][] {
  const out: [string, number][] = [];
  for (const l of lines) {
    const hit = out.find(([x]) => x === l);
    if (hit) hit[1] += 1;
    else out.push([l, 1]);
  }
  return out;
}
