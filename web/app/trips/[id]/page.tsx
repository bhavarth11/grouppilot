"use client";

// The trip page: trip on the left, copilot chat with its steps in the middle, quote and change preview on the
// right. Builder 2 owns this page; keep it calling the API only (no business rules in the browser).

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, inr, type ChatMessage, type Preview, type Quote, type Step, type Trip } from "@/lib/api";

type ChatState = { mode: string; messages: ChatMessage[]; steps: Step[] };
type TurnResult = { reply: string; steps: Step[] };

export default function TripPage() {
  const { id } = useParams<{ id: string }>();
  const [trip, setTrip] = useState<Trip | null>(null);
  const [chat, setChat] = useState<ChatState | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [t, c, q] = await Promise.all([
      api<Trip>(`/trips/${id}`),
      api<ChatState>(`/trips/${id}/copilot`),
      api<Quote | null>(`/trips/${id}/quote`),
    ]);
    setTrip(t);
    setChat(c);
    setQuote(q);
  }, [id]);

  useEffect(() => {
    refresh().catch((e) => setNote(String(e)));
  }, [refresh]);

  async function send(message: string) {
    if (!message.trim()) return;
    setBusy(true);
    setNote(null);
    try {
      const r = await api<TurnResult>(`/trips/${id}/copilot`, {
        method: "POST",
        body: JSON.stringify({ text: message }),
      });
      const proposed = r.steps.find((s) => s.tool === "propose_booking" && s.ok);
      if (proposed) {
        const changeId = proposed.summary.split(" ")[2];
        setPreview(await api<Preview>(`/changes/${changeId}`));
      }
      setText("");
      await refresh();
    } catch (e) {
      setNote(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function approve() {
    if (!preview) return;
    setBusy(true);
    try {
      await api(`/changes/${preview.diff.change_id}/approve`, { method: "POST", body: JSON.stringify({ approver: "agent" }) });
      setNote("Approved. Execution arrives with the safe write layer.");
      setPreview(await api<Preview>(`/changes/${preview.diff.change_id}`));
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
            <p className="muted">Who pays: {trip.payer_preset.replaceAll("_", " ")}{trip.sponsor ? ` (${trip.sponsor})` : ""}</p>
            {trip.brief && <p className="msg user">{trip.brief}</p>}
          </>
        )}
      </section>

      <section className="panel">
        <h2>Copilot {chat && <span className="muted">({chat.mode})</span>}</h2>
        {chat?.messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>{m.text}</div>
        ))}
        {chat && chat.steps.length > 0 && (
          <details>
            <summary className="muted">{chat.steps.length} steps</summary>
            {chat.steps.map((s, i) => (
              <div key={i} className={`step ${s.ok ? "" : "bad"}`}>{s.ok ? "✓" : "✗"} {s.summary}</div>
            ))}
          </details>
        )}
        <textarea
          value={text}
          placeholder={'Try "Plan this from the brief", then "book it"'}
          onChange={(e) => setText(e.target.value)}
        />
        <p>
          <button disabled={busy} onClick={() => send(text)}>{busy ? "Working…" : "Send"}</button>{" "}
          <button disabled={busy} onClick={() => send("Plan this from the brief")}>Plan from brief</button>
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
            <p>{preview.diff.summary}: <b>{inr(preview.diff.total_charge_paise)}</b></p>
            <ol>
              {preview.diff.ops.map((o) => (
                <li key={o.seq} className={o.reversible ? "" : "warn"}>{o.params.label ?? o.op}</li>
              ))}
            </ol>
            {[...preview.checks, ...preview.policy].map((c) => (
              <div key={c.name} className={`step ${c.ok ? "" : "bad"}`}>{c.ok ? "✓" : "✗"} {c.detail}</div>
            ))}
            <p><button disabled={busy || !preview.can_approve} onClick={approve}>Approve {inr(preview.diff.total_charge_paise)}</button></p>
          </>
        )}
      </section>
    </div>
  );
}
