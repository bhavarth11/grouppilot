"use client";

// The trip workspace: where the trip is (progress strip), the plan the copilot built, and the copilot itself.
// Approval happens only in the review drawer. Business rules stay in the API; this page calls it and shows it.

import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { BadgeCheck, Building2, CalendarDays, Clock3, MapPin, TriangleAlert, Users } from "lucide-react";
import {
  api,
  type ChatMessage,
  type GuestLink,
  type PayerPreset,
  type Plan,
  type Preview,
  type Progress,
  type Step,
  type TripDetail,
} from "@/lib/api";
import { streamTurn, toolLabel } from "@/lib/stream";
import { emit, on } from "@/lib/bus";
import { useData } from "@/lib/store";
import { dateRange, day, inr, KIND_LABEL, nights, tidy, time } from "@/lib/format";
import { ActivityList } from "@/components/ActivityList";
import { CopilotPanel, type LiveTurn } from "@/components/trip/CopilotPanel";
import { BriefCard, PlanView } from "@/components/trip/PlanView";
import { MoveOptions, type MoveComparison } from "@/components/trip/MoveOptions";
import { MOVE_ASK, ZENITH } from "@/components/tour/steps";
import { changeCopy, netText, refundLessCharges } from "@/lib/change";
import { ProgressStrip } from "@/components/trip/ProgressStrip";
import { ReviewDrawer } from "@/components/trip/ReviewDrawer";
import { PaymentsPanel, TravellersTable } from "@/components/trip/TripTabs";
import { Badge, Button, Callout, Card, CardHeader, Skeleton, StagePill, Tabs } from "@/components/ui";
import type { Activity } from "@/lib/api";

type Chat = { mode: string; messages: (ChatMessage & { at?: string })[]; steps: Step[] };
type Tab = "plan" | "travellers" | "payments" | "activity";
const PROPOSERS = ["propose_booking", "propose_rebooking", "propose_trip_move", "propose_drop_travellers", "propose_calling_off_trip", "propose_name_correction", "propose_experience", "propose_join_travellers"];
const PLANNERS = ["build_quote", "revise_quote"];
const CITY: Record<string, string> = { DEL: "Delhi", BOM: "Mumbai", BLR: "Bengaluru" };
const WHATIF_NOTE: Record<string, string> = {
  rollback: "TBO is set to reject the first air ticket. Approve to watch GroupPilot undo every step already done, in reverse order.",
  timeout: "TBO will take the hotel booking but its reply will time out. Approve to watch GroupPilot check with TBO before it retries.",
};

export default function TripPage() {
  const { id } = useParams<{ id: string }>();
  const { refresh: refreshDesk } = useData();
  const [trip, setTrip] = useState<TripDetail | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [chat, setChat] = useState<Chat | null>(null);
  const [links, setLinks] = useState<GuestLink[]>([]);
  const [presets, setPresets] = useState<PayerPreset[]>([]);
  const [activity, setActivity] = useState<Activity[]>([]);
  const [moves, setMoves] = useState<MoveComparison | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [drawer, setDrawer] = useState(false);
  const [live, setLive] = useState<LiveTurn | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("plan");
  const [whatif, setWhatif] = useState<string | null>(null);
  const busyRef = useRef(false);

  const refresh = useCallback(async () => {
    const [t, c, p, g, a, mv] = await Promise.all([
      api<TripDetail>(`/trips/${id}`),
      api<Chat>(`/trips/${id}/copilot`),
      api<Plan>(`/views/trips/${id}/plan`),
      api<GuestLink[]>(`/trips/${id}/guest-links`),
      api<Activity[]>(`/views/activity?trip_id=${id}&limit=40`),
      api<MoveComparison | null>(`/views/trips/${id}/moves`).catch(() => null),
    ]);
    setTrip(t);
    setMoves(mv);
    setChat(c);
    setPlan(p);
    setLinks(g);
    setActivity(a);
    refreshDesk();
  }, [id, refreshDesk]);

  useEffect(() => {
    refresh().catch((e) => setNote(String(e)));
    api<PayerPreset[]>("/payer-presets").then(setPresets).catch(() => setPresets([]));
  }, [refresh]);

  useEffect(() => on("demo-reset", () => {
    setPreview(null);
    setProgress(null);
    setDrawer(false);
    refresh().catch(() => {});
  }), [refresh]);
  useEffect(() => on("flight-cancelled", () => refresh().catch(() => {})), [refresh]);

  const openChange = useCallback(async (changeId: string, show = true) => {
    const pv = await api<Preview>(`/changes/${changeId}`);
    if (pv.diff.trip_id !== id) return;
    setPreview(pv);
    const p = await api<Progress>(`/trips/${id}/changes/${changeId}/progress`);
    setProgress(["proposed", "approved"].includes(p.status) ? null : p);
    if (show) {
      setDrawer(true);
      emit("review-open");
    }
  }, [id]);

  // A bot (MCP) or the approvals page links here with ?change=chg_… to review that change.
  useEffect(() => {
    const qs = new URLSearchParams(window.location.search);
    const changeId = qs.get("change");
    if (changeId && /^chg_[0-9a-f]+$/.test(changeId)) openChange(changeId).catch((e) => setNote(`Couldn't open change ${changeId}: ${String(e)}`));
    setWhatif(qs.get("whatif"));
  }, [openChange]);

  const send = useCallback(async (message: string) => {
    if (!message.trim() || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setNote(null);
    setDrawer(false);
    setLive({ text: message, steps: [], running: "Thinking", notes: [], started: Date.now() });
    let proposed: string | null = null;
    let planned = false;
    let compared = false;
    try {
      await streamTurn(id, message, (e) => {
        switch (e.event) {
          case "thinking":
            setLive((t) => t && { ...t, running: "Thinking" });
            break;
          case "note":
            setLive((t) => t && { ...t, notes: [...t.notes, e.data.text] });
            break;
          case "tool_start":
            setLive((t) => t && { ...t, running: toolLabel(e.data.tool, e.data.input) });
            break;
          case "step":
            setLive((t) => t && { ...t, steps: [...t.steps, e.data], running: null });
            break;
          case "fallback":
            setNote(e.data.reason);
            break;
          case "error":
            setNote(e.data.detail);
            break;
          case "reply": {
            const p = e.data.steps.find((x) => PROPOSERS.includes(x.tool) && x.ok);
            proposed = p?.summary.match(/chg_[0-9a-f]+/)?.[0] ?? null;
            planned = e.data.steps.some((x) => PLANNERS.includes(x.tool) && x.ok);
            compared = e.data.steps.some((x) => x.tool === "compare_trip_moves" && x.ok);
            break;
          }
        }
      });
      await refresh();
      if (proposed) {
        await openChange(proposed, false);
        setTab("plan");
        emit("change-proposed", proposed);
      }
      if (planned) {
        setTab("plan");
        emit("plan-ready");
      }
      if (compared) emit("moves-ready");
    } catch (e) {
      setNote(String(e));
    } finally {
      setLive(null);
      setBusy(false);
      busyRef.current = false;
      emit("action-done");
    }
  }, [id, refresh, openChange]);

  const approve = useCallback(async () => {
    if (!preview || busyRef.current) return;
    const changeId = preview.diff.change_id;
    busyRef.current = true;
    setBusy(true);
    setNote(null);
    try {
      const tok = await api<{ token: string }>(`/changes/${changeId}/approve`, { method: "POST", body: JSON.stringify({ approver: "agent" }) });
      const outcome = { done: false, error: null as string | null };
      api(`/changes/${changeId}/execute`, { method: "POST", body: JSON.stringify({ token: tok.token }) })
        .catch((e) => { outcome.error = String(e); })
        .finally(() => { outcome.done = true; });
      let last: Progress | null = null;
      for (;;) {
        await new Promise((r) => setTimeout(r, 450));
        last = await api<Progress>(`/trips/${id}/changes/${changeId}/progress`);
        if (last.status !== "approved") setProgress(last);
        if (last.finished || outcome.done) break;
      }
      last = await api<Progress>(`/trips/${id}/changes/${changeId}/progress`);
      setProgress(last);
      if (outcome.error && !last.finished) setNote(outcome.error);
      await refresh();
      setWhatif(null);
      emit(last.status === "done" ? "executed" : "rolled-back", changeId);
    } catch (e) {
      setNote(String(e));
    } finally {
      setBusy(false);
      busyRef.current = false;
      emit("action-done");
    }
  }, [preview, id, refresh]);

  // Commands from the guided demo.
  useEffect(() => on("cmd:send", (t) => send(String(t))), [send]);
  useEffect(() => on("cmd:approve", () => approve()), [approve]);
  useEffect(() => on("cmd:close-review", () => setDrawer(false)), []);
  useEffect(() => on("cmd:open-review", () => {
    const open = plan?.trip.open_change?.change_id ?? preview?.diff.change_id;
    if (open) openChange(open).catch(() => {});
  }), [plan, preview, openChange]);

  // What-if from the menu: plan and propose on this trip, then open the review with the failure armed.
  const ranWhatif = useRef(false);
  useEffect(() => {
    if (!whatif || !plan || ranWhatif.current) return;
    ranWhatif.current = true;
    (async () => {
      if (!plan.quote) await send("Plan this from the brief");
      const fresh = await api<Plan>(`/views/trips/${id}/plan`);
      if (fresh.trip.open_change) await openChange(fresh.trip.open_change.change_id);
      else await send("Book it").then(() => api<Plan>(`/views/trips/${id}/plan`)).then((p) => p.trip.open_change && openChange(p.trip.open_change.change_id));
    })().catch((e) => setNote(String(e)));
  }, [whatif, plan, id, send, openChange]);

  async function switchPreset(preset: string) {
    setBusy(true);
    try {
      await api(`/trips/${id}/payer-preset`, { method: "PUT", body: JSON.stringify({ payer_preset: preset }) });
      setPreview(null);
      await refresh();
    } catch (e) {
      setNote(String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!trip || !plan) {
    return (
      <div className="space-y-4 px-6 py-6">
        <Skeleton className="h-10 w-96" />
        <Skeleton className="h-14" />
        <div className="grid grid-cols-[1fr_420px] gap-5"><Skeleton className="h-[480px]" /><Skeleton className="h-[480px]" /></div>
      </div>
    );
  }

  const card = plan.trip;
  const open = card.open_change;
  const executing = !!progress && !progress.finished;
  const lastDone = card.changes.find((c) => c.status === "done");
  const suggestions = chips(trip, plan);

  return (
    <div className="px-6 py-5">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-[21px] font-semibold tracking-tight">{trip.name}</h1>
            <StagePill stage={card.stage} />
            <Badge tone="neutral">{KIND_LABEL[trip.kind] ?? trip.kind}</Badge>
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-muted">
            <span className="flex items-center gap-1.5"><CalendarDays className="h-3.5 w-3.5" />{dateRange(trip.start_date, trip.end_date)} · {nights(trip.start_date, trip.end_date)} nights</span>
            <span className="flex items-center gap-1.5"><MapPin className="h-3.5 w-3.5" />{card.destination_name}</span>
            <span className="flex items-center gap-1.5"><Users className="h-3.5 w-3.5" />{trip.travellers} travellers · {Object.entries(trip.by_origin).map(([o, n]) => `${n} ${o}`).join(" · ")}</span>
            {trip.must_arrive_by && <span className="flex items-center gap-1.5"><Clock3 className="h-3.5 w-3.5" />Land by {time(trip.must_arrive_by)}, {day(trip.must_arrive_by)}</span>}
            {trip.sponsor && <span className="flex items-center gap-1.5"><Building2 className="h-3.5 w-3.5" />{trip.sponsor}</span>}
          </div>
        </div>
        <label className="flex items-center gap-2 text-[12.5px] text-muted">
          Who pays
          <select
            value={trip.payer_preset}
            disabled={busy || !!open}
            onChange={(e) => switchPreset(e.target.value)}
            className="h-8.5 max-w-[300px] rounded-lg border border-line bg-white px-2.5 text-[13px] text-ink shadow-card outline-none focus:ring-4 focus:ring-brand-100"
          >
            {presets.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
          </select>
        </label>
      </div>

      <ProgressStrip stage={card.stage} executing={executing} />

      <div className="mt-5 grid gap-5 xl:grid-cols-[minmax(0,1fr)_420px]">
        <div className="min-w-0 space-y-4">
          {card.disruptions.length > 0 && !open && (
            <Callout
              tone="red"
              icon={<TriangleAlert className="h-4 w-4" />}
              title={`${card.disruptions.map((d) => d.flight).join(", ")} cancelled by the airline`}
              action={<Button size="sm" variant="danger" onClick={() => send(`IndiGo cancelled ${card.disruptions[0].flight}. What do we do?`)} disabled={busy}>Ask the copilot</Button>}
            >
              {card.disruptions.reduce((a, d) => a + d.travellers, 0)} travellers affected on PNR {card.disruptions.map((d) => d.pnr).join(", ")}. TBO has released the seats; refunds are due.
            </Callout>
          )}
          {open && (
            <Callout
              tone="amber"
              icon={<BadgeCheck className="h-4 w-4" />}
              title={changeCopy(open.kind) ? `${changeCopy(open.kind)?.ready} ready for your approval${netText(open)}` : `${open.kind.includes("rebook") ? "Rebooking" : "Booking"} ready for your approval · ${inr(open.total_charge_paise)}`}
              action={<Button variant="dark" size="md" data-tour="review-button" onClick={() => openChange(open.change_id)}>Review and approve</Button>}
            >
              {tidy(open.summary)}. Proposed by the copilot; nothing {changeCopy(open.kind) ? "changes" : "is booked"} until you approve.
              {open.total_refund_paise > 0 && (refundLessCharges(open.kind)
                ? <> {inr(open.total_refund_paise)} refund less {inr(open.total_charge_paise)} in charges.</>
                : <> Refunds {inr(open.total_refund_paise)}.</>)}
            </Callout>
          )}
          {!open && lastDone && (
            <Callout
              tone="green"
              icon={<BadgeCheck className="h-4 w-4" />}
              title={changeCopy(lastDone.kind) ? `${changeCopy(lastDone.kind)?.done} · ${tidy(lastDone.summary)}` : `Booked on TBO · ${inr(lastDone.total_charge_paise)}`}
              action={<Button size="sm" onClick={() => openChange(lastDone.change_id)}>{changeCopy(lastDone.kind) ? "View the change" : "View the booking"}</Button>}
            >
              {lastDone.steps} steps ran in order and are in the audit log.{" "}
              {["add_experience", "add_traveller"].includes(lastDone.kind)
                ? "The bookings already made weren't touched."
                : changeCopy(lastDone.kind)
                ? "Airline requests show as pending until the airline confirms."
                : "GroupPilot is watching these PNRs for cancellations."}
            </Callout>
          )}

          {moves && moves.options.length > 0 && (
            <MoveOptions moves={moves} busy={busy} onPick={(n) => send(`Go with option ${n}`)} />
          )}

          <Tabs<Tab>
            value={tab}
            onChange={setTab}
            items={[
              { id: "plan", label: plan.quote ? "Plan and quote" : "Brief" },
              { id: "travellers", label: "Travellers", count: trip.travellers },
              { id: "payments", label: "Guest payments", count: links.length || undefined },
              { id: "activity", label: "Activity", count: activity.length || undefined },
            ]}
          />

          {tab === "plan" && (plan.quote ? (
            <div className="space-y-5">
              <PlanView plan={plan} trip={trip} />
              <details className="group">
                <summary className="cursor-pointer list-none text-[12.5px] font-medium text-muted hover:text-ink">Show the original brief</summary>
                <div className="mt-3"><BriefCard trip={trip} /></div>
              </details>
            </div>
          ) : (
            <BriefCard trip={trip} onPlan={() => send("Plan this from the brief")} busy={busy} />
          ))}
          {tab === "travellers" && <TravellersTable trip={trip} />}
          {tab === "payments" && <PaymentsPanel links={links} />}
          {tab === "activity" && (
            <Card>
              <CardHeader title="Activity" sub="Every copilot step, proposal, approval and TBO call for this trip" />
              <div className="px-5 py-3"><ActivityList items={activity} /></div>
            </Card>
          )}
        </div>

        <div className="guide-offset xl:sticky xl:top-[72px] xl:h-[calc(100vh-150px)]">
          <CopilotPanel chat={chat} live={live} busy={busy} note={note} suggestions={suggestions} onSend={send} onDismissNote={() => setNote(null)} />
        </div>
      </div>

      <ReviewDrawer
        open={drawer}
        preview={preview}
        progress={progress}
        busy={busy}
        version={trip.version}
        banner={whatif && !progress ? WHATIF_NOTE[whatif] : null}
        onClose={() => setDrawer(false)}
        onApprove={approve}
      />
    </div>
  );
}

// What an agent would most likely say next, given where the trip is.
function chips(trip: TripDetail, plan: Plan): { text: string; tour?: string }[] {
  const stage = plan.trip.stage;
  if (!plan.quote) return [{ text: "Plan this from the brief", tour: "chip-plan" }];
  if (stage === "disrupted") return [{ text: `IndiGo cancelled ${plan.trip.disruptions[0]?.flight ?? "the flight"}. What do we do?` }];
  if (stage === "approve" || stage === "cancelled") return [];
  if (stage === "booked") {
    if (trip.trip_id !== ZENITH) return [{ text: "Plans changed. Can we push the trip by a week?" }, { text: "Any disruptions on this trip?" }];
    // One example of each everyday change after booking; an example disappears once it has been done.
    const here = new Set(trip.traveller_list.filter((t) => t.status === "active").map((t) => t.name));
    const out: { text: string; tour?: string }[] = [];
    if (!plan.trip.changes.some((c) => c.kind === "move_trip" && c.status === "done")) out.push({ text: MOVE_ASK, tour: "chip-move" });
    if (here.has("Pooja Shetty") && here.has("Nikhil Patil")) out.push({ text: "Pooja Shetty and Nikhil Patil have dropped out. What do we get back?" });
    if (!here.has("Isha Kapoor")) out.push({ text: "Isha Kapoor and Dev Malhotra are joining late from Mumbai" });
    if (!plan.experiences.length) out.push({ text: "Any experiences for the whole group on the first evening?" });
    if (here.has("Rajat Verma")) out.push({ text: "Rajat Verma's ID says Rajat Varma. Can you fix the name?" });
    out.push({ text: "Zenith wants to cancel the whole offsite. What do we get back?" });
    return out;
  }
  const origins = Object.keys(trip.by_origin);
  const group = origins.includes("DEL") ? "DEL" : origins[origins.length - 1];
  const out: { text: string; tour?: string }[] = [{ text: `Move the ${CITY[group] ?? group} group to the Air India flight` }];
  if (trip.payer_preset === "sponsor_topup") out.push({ text: "Add a single-room top-up for Priya" });
  out.push({ text: "Book it", tour: "chip-book" });
  return out;
}
