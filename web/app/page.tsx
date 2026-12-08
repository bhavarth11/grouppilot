"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type TripSummary } from "@/lib/api";

export default function Home() {
  const [trips, setTrips] = useState<TripSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<TripSummary[]>("/trips").then(setTrips).catch((e) => setError(String(e)));
  }, []);

  return (
    <div className="panel">
      <h2>Trips</h2>
      {error && <p className="warn">Can&apos;t reach the API: {error}</p>}
      {!trips && !error && <p className="muted">Loading…</p>}
      {trips?.map((t) => (
        <p key={t.trip_id}>
          <Link href={`/trips/${t.trip_id}`}>{t.name}</Link>{" "}
          <span className="muted">
            {t.travellers} travellers to {t.destination}, from {t.start_date} · {t.status}
          </span>
        </p>
      ))}
    </div>
  );
}
