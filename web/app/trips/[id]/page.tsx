"use client";

// The trip page: trip on the left, copilot chat with its steps in the middle, quote and change preview on the
// right. Builder 2 owns this page; keep it calling the API only (no business rules in the browser).

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  api,
  inr,
  type ChatMessage,
  type GuestLink,
  type PayerPreset,
  type Preview,
  type Progress,
  type Quote,
  type Step,
  type Trip,
} from "@/lib/api";
import { streamTurn, toolLabel } from "@/lib/stream";

type ChatState = { mode: string; messages: ChatMessage[]; steps: Step[] };
// The turn in progress, built from streamed events: finished steps, the tool running now, and notes.
type LiveTurn = { text: string; steps: Step[]; running: string | null; notes: string[] };

// Tools that create a change for the agent to approve: their step summary names the change id.
const PROPOSERS = ["propose_booking", "propose_rebooking"];
const ICON: Record<string, string> = { pending: "○", running: "◐", done: "✓", failed: "✗", compensated: "↺", skipped: "–" };
const CITY: Record<string, string> = { DEL: "Delhi", BOM: "Mumbai", BLR: "Bengaluru" };

export default function TripPage() {
  const { id } = useParams<{ id: string }>();
  const [trip, setTrip] = useState<Trip | null>(null);
  const [chat, setChat] = useState<ChatState | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [live, setLive] = useState<LiveTurn | null>(null);
  const [presets, setPresets] = useState<PayerPreset[]>([]);
  const [links, setLinks] = useState<GuestLink[]>([]);
  const [progress, setProgress] = useState<Progress | null>(null);

  const refresh = useCallback(async () => {
    const [t, c, q, g] = await Promise.all([
      api<Trip>(`/trips/${id}`),
      api<ChatState>(`/trips/${id}/copilot`),
      api<Quote | null>(`/trips/${id}/quote`),
      api<GuestLink[]>(`/trips/${id}/guest-links`),
    ]);
    setTrip(t);
    setChat(c);
    setQuote(q);
    setLinks(g);
  }, [id]);

  useEffect(() => {
    api<PayerPreset[]>("/payer-presets").then(setPresets).catch(() => setPresets([]));
  }, []);

  async function switchPreset(preset: string) {
    setBusy(true);
    setNote(null);
    try {
      await api(`/trips/${id}/payer-preset`, { method: "PUT", body: JSON.stringify({ payer_preset: preset }) });
      setPreview(null); // a change proposed under the old split can't be approved any more
      await refresh();
    } catch (e) {
      setNote(String(e));
    } finally {
      setBusy(false);
    }
  }

  // A bot (MCP) links the agent here with ?change=chg_… so they can review and approve that change.
  useEffect(() => {
    const changeId = new URLSearchParams(window.location.search).get("change");
    if (!changeId || !/^chg_[0-9a-f]+$/.test(changeId)) return;
    (async () => {
      try {
        const pv = await api<Preview>(`/changes/${changeId}`);
        if (pv.diff.trip_id !== id) return;
        setPreview(pv);
        const p = await api<Progress>(`/trips/${id}/changes/${changeId}/progress`);
        if (!["proposed", "approved"].includes(p.status)) setProgress(p);
      } catch (e) {
        setNote(`Couldn't open change ${changeId}: ${String(e)}`);
      }
    })();
  }, [id]);

  useEffect(() => {
    refresh().catch((e) => setNote(String(e)));
  }, [refresh]);

  async function send(message: string) {
    if (!message.trim()) return;
    setBusy(true);
    setNote(null);
    setText("");
    setLive({ text: message, steps: [], running: "Thinking", notes: [] });
    try {
      await streamTurn(id, message, async (e) => {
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
            const proposed = e.data.steps.find((x) => PROPOSERS.includes(x.tool) && x.ok);
            const changeId = proposed?.summary.match(/chg_[0-9a-f]+/)?.[0];
            if (changeId) {
              setPreview(await api<Preview>(`/changes/${changeId}`));
              setProgress(null);
            }
            break;
          }
        }
      });
      await refresh();
    } catch (e) {
      setNote(String(e));
    } finally {
      setLive(null);
      setBusy(false);
    }
  }

  async function approve() {
    if (!preview) return;
    const changeId = preview.diff.change_id;
    setBusy(true);
    setNote(null);
    try {
      const tok = await api<{ token: string }>(`/changes/${changeId}/approve`, {
        method: "POST",
        body: JSON.stringify({ approver: "agent" }),
      });
      setPreview(await api<Preview>(`/changes/${changeId}`));
      // Execute runs on the server while this page polls each step's status.
      const outcome = { done: false, error: null as string | null };
      api(`/changes/${changeId}/execute`, { method: "POST", body: JSON.stringify({ token: tok.token }) })
        .catch((e) => {
          outcome.error = String(e);
        })
        .finally(() => {
          outcome.done = true;
        });
      for (;;) {
        const p = await api<Progress>(`/trips/${id}/changes/${changeId}/progress`);
        setProgress(p);
        if (p.finished || outcome.done) break;
        await new Promise((r) => setTimeout(r, 700));
      }
      setProgress(await api<Progress>(`/trips/${id}/changes/${changeId}/progress`));
      const err = outcome.error as string | null;
      if (err) {
        setNote(err.startsWith("501") ? "Approved. Booking isn't switched on yet: the safe write layer is still being built." : err);
      }
      await refresh();
    } catch (e) {
      setNote(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid">
      <section className="panel">
        <h2>{trip?.name ?? "Trip"}</h2>
        {trip && (
          <>
            <p className="muted">
              {trip.travellers} travellers to {trip.destination}, {trip.start_date} to {trip.end_date}
            </p>
            <p>
              {Object.entries(trip.by_origin)
                .map(([o, n]) => `${n} from ${o}`)
                .join(", ")}
            </p>
            <h3>Who pays</h3>
            <select value={trip.payer_preset} disabled={busy} onChange={(e) => switchPreset(e.target.value)}>
              {presets.map((p) => (
                <option key={p.id} value={p.id}>{p.label}</option>
              ))}
            </select>
            {trip.sponsor && <p className="muted small">Sponsor: {trip.sponsor}</p>}
            {trip.brief && <p className="msg user">{trip.brief}</p>}
          </>
        )}
        {quote && links.length > 0 && (
          <details open>
            <summary><b>Guest links</b> <span className="muted">({links.length})</span></summary>
            <table>
              <tbody>
                {links.map((l) => (
                  <tr key={l.token}>
                    <td>
                      <Link href={l.path} target="_blank">{l.name}</Link>
                      <div className="muted small">{l.kind === "payer" ? "sponsor" : `${l.travellers} travelling`}</div>
                    </td>
                    <td className="num">
                      {l.owed_paise > 0 ? inr(l.owed_paise) : <span className="muted">covered</span>}
                      {l.paid_paise > 0 && (
                        <div className={`small ${l.paid_paise >= l.owed_paise ? "ok" : "muted"}`}>
                          {l.paid_paise >= l.owed_paise ? "paid" : `${inr(l.paid_paise)} paid`}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        )}
      </section>

      <section className="panel">
        <h2>Copilot {chat && <span className="muted">({chat.mode})</span>}</h2>
        {chat?.messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>{m.text}</div>
        ))}
        {chat && chat.steps.length > 0 && !live && (
          <details>
            <summary className="muted">{chat.steps.length} steps so far</summary>
            {chat.steps.map((s, i) => (
              <div key={i} className={`step ${s.ok ? "" : "bad"}`}>{s.ok ? "✓" : "✗"} {s.summary}</div>
            ))}
          </details>
        )}
        {live && (
          <>
            <div className="msg user">{live.text}</div>
            <div className="msg assistant working">
              {live.notes.map((n, i) => (
                <p key={`n${i}`} className="note">{n}</p>
              ))}
              {live.steps.map((s, i) => (
                <div key={i} className={`step ${s.ok ? "" : "bad"}`}>{s.ok ? "✓" : "✗"} {s.summary}</div>
              ))}
              {live.running && <div className="step running">{live.running}…</div>}
            </div>
          </>
        )}
        <textarea
          value={text}
          placeholder={'Try "Plan this from the brief", then "book it"'}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(text);
          }}
        />
        <p className="chips">
          <button disabled={busy} onClick={() => send(text)}>{busy ? "Working…" : "Send"}</button>
          {suggestions(trip, quote).map((x) => (
            <button key={x} className="chip" disabled={busy} onClick={() => send(x)}>{x}</button>
          ))}
        </p>
        {note && <p className="warn">{note}</p>}
      </section>

      <section className="panel">
        <h2>Quote</h2>
        {!quote && <p className="muted">No quote yet.</p>}
        {quote && (
          <>
            <div className="big">{inr(quote.total_paise)}</div>
            <p className="muted">{inr(quote.per_head_paise)} a head · {quote.markup_pct}% markup</p>
            <table>
              <tbody>
                {quote.by_payer.map((p) => (
                  <tr key={p.payer_id}>
                    <td>{p.payer_name}</td>
                    <td className="num">{inr(p.amount_paise)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {quote.warnings.map((w, i) => (
              <p key={i} className="warn">{w}</p>
            ))}
          </>
        )}
        {preview && (
          <>
            <h2>Change to approve</h2>
            <p>
              {preview.diff.summary}: <b>{inr(preview.diff.total_charge_paise)}</b>
              {preview.diff.total_refund_paise > 0 && <> · refunds <b>{inr(preview.diff.total_refund_paise)}</b></>}
            </p>
            {preview.diff.before.length > 0 && (
              <ul className="small">
                {preview.diff.before.map((x) => <li key={x} className="muted">{x}</li>)}
                {preview.diff.after.map((x) => <li key={x}>{x}</li>)}
              </ul>
            )}
            {!progress && (
              <>
              <ol>
                {preview.diff.ops.map((o) => (
                  <li key={o.seq} className={o.reversible ? "" : "warn"}>{o.params.label ?? o.op}</li>
                ))}
              </ol>
              {[...preview.checks, ...preview.policy].map((c) => (
                <div key={c.name} className={`step ${c.ok ? "" : "bad"}`}>{c.ok ? "✓" : "✗"} {c.detail}</div>
              ))}
              </>
            )}
            {!progress && (
              <p><button disabled={busy || !preview.can_approve} onClick={approve}>Approve {inr(preview.diff.total_charge_paise)}</button></p>
            )}
          </>
        )}
        {progress && (
          <>
            <h2>Booking: {progress.status.replaceAll("_", " ")}</h2>
            <p className="muted small">
              {progress.counts.done ?? 0} of {progress.steps.length} steps done
              {progress.counts.compensated ? `, ${progress.counts.compensated} undone` : ""}
            </p>
            <ol className="exec">
              {progress.steps.map((x) => (
                <li key={x.seq} className={`exec-${x.status}`}>
                  <span className="icon">{ICON[x.status] ?? "·"}</span> {x.label}
                  {!x.reversible && <span className="tag">can&apos;t be undone</span>}
                  {x.attempts > 1 && <span className="muted small"> · {x.attempts} tries</span>}
                </li>
              ))}
            </ol>
          </>
        )}
      </section>
    </div>
  );
}

// Next things an agent would say, from the trip and whether a quote exists yet.
function suggestions(trip: Trip | null, quote: Quote | null): string[] {
  if (!trip) return [];
  if (!quote) return ["Plan this from the brief"];
  const origins = Object.keys(trip.by_origin);
  const group = origins.includes("DEL") ? "DEL" : origins[origins.length - 1];
  const out = [`Move the ${CITY[group] ?? group} group to the Air India flight`];
  if (trip.payer_preset === "sponsor_topup") out.push("Add a single-room top-up for Priya");
  out.push("Book it");
  return out;
}
