"use client";

// The guest link: a household's (or a sponsor's) own view of the trip, what they owe, and a mock Pay button.
// No money moves: paying records a payment line against their wallet.

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, inr, type GuestView } from "@/lib/api";

const PRODUCT: Record<string, string> = { air: "Flight", hotel: "Hotel", transfer: "Transfer" };

function day(iso: string) {
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export default function GuestPage() {
  const { token } = useParams<{ token: string }>();
  const [view, setView] = useState<GuestView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(() => {
    api<GuestView>(`/guest/${token}`).then(setView).catch((e) => setError(String(e)));
  }, [token]);
  useEffect(load, [load]);

  async function pay() {
    if (!view) return;
    setBusy(true);
    try {
      const paid = view.due_paise;
      setView(await api<GuestView>(`/guest/${token}/pay`, { method: "POST", body: "{}" }));
      setDone(`Paid ${inr(paid)}. This is a demo: no money moved.`);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  if (error) return <div className="panel narrow"><p className="warn">{error.replace(/^\d+ /, "")}</p></div>;
  if (!view) return <div className="panel narrow"><p className="muted">Loading…</p></div>;

  return (
    <div className="panel narrow">
      <p className="muted">{view.trip.name}</p>
      <h2>{view.name}</h2>
      <p className="muted">
        {day(view.trip.start_date)} to {day(view.trip.end_date)} · {view.trip.destination}
      </p>

      {view.travellers.length > 0 && (
        <>
          <h3>Travelling</h3>
          {view.travellers.map((t) => (
            <p key={t.name} className="row">
              <span>{t.name}{t.pax_type !== "adult" ? ` (${t.pax_type})` : ""}</span>
              <span className="muted">from {t.origin}{t.notes ? ` · ${t.notes}` : ""}</span>
            </p>
          ))}
        </>
      )}

      {!view.quote_id && <p className="muted">Your agent is still putting the trip together. Check back soon.</p>}

      {view.lines.length > 0 && (
        <>
          <h3>What you pay for</h3>
          <table>
            <tbody>
              {view.lines.map((l, i) => (
                <tr key={i}>
                  <td>
                    {PRODUCT[l.product] ?? l.product}: {l.description}
                    {l.is_topup && <span className="tag">top-up</span>}
                    <div className="muted small">
                      {l.travellers} {l.travellers === 1 ? "person" : "people"}
                      {l.cancel_by ? ` · free cancellation until ${day(l.cancel_by)}` : ""}
                      {!l.refundable && l.product === "air" ? " · ticketed once paid" : ""}
                    </div>
                  </td>
                  <td className="num">{inr(l.amount_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      {view.covered_by.map((c) => (
        <p key={c.payer} className="covered">
          {c.payer} is covering {view.lines.length ? "the rest" : "your trip"}: {inr(c.amount_paise)}.
        </p>
      ))}

      {view.quote_id && (view.owed_paise > 0 || view.paid_paise > 0) && (
        <div className="due">
          <p className="row"><span>Total</span><span>{inr(view.owed_paise)}</span></p>
          {view.paid_paise > 0 && <p className="row muted"><span>Paid</span><span>{inr(view.paid_paise)}</span></p>}
          <p className="row big"><span>Due</span><span>{inr(view.due_paise)}</span></p>
          {view.due_paise > 0 ? (
            <button disabled={busy} onClick={pay}>{busy ? "Paying…" : `Pay ${inr(view.due_paise)}`}</button>
          ) : (
            <p className="ok">All paid. Thank you!</p>
          )}
          <p className="muted small">Demo payment: nothing is charged.</p>
        </div>
      )}
      {done && <p className="ok">{done}</p>}
    </div>
  );
}
