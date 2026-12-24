// Thin client for the GroupPilot API. Types mirror contracts/*.schema.json (the lead owns those).
import { stateHeaders } from "@/lib/demoState";

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** What to show when a request fails: TBO or API errors as they are, never a page of HTML from the host. */
export function errorText(status: number, body: string): string {
  if (/^\s*</.test(body)) {
    return status === 403
      ? "The demo's host is checking this browser because of heavy traffic. Wait a minute, then reload the page: your demo is saved."
      : `The demo's host answered ${status}. Reload the page and try again: your demo is saved.`;
  }
  return `${status} ${body}`;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const sync = stateHeaders(init?.method ?? "GET", path);
  const r = await fetch(`${API}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...sync.headers, ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!r.ok) {
    const body = await r.text();
    sync.done(r);
    throw new Error(errorText(r.status, body));
  }
  const data = (await r.json()) as T;
  sync.done(r);
  return data;
}

export function inr(paise: number): string {
  return "₹" + Math.round(paise / 100).toLocaleString("en-IN");
}

export type TripSummary = {
  trip_id: string;
  name: string;
  kind: string;
  status: string;
  start_date: string;
  travellers: number;
  destination: string;
};

export type Trip = {
  trip_id: string;
  name: string;
  status: string;
  destination: string;
  start_date: string;
  end_date: string;
  must_arrive_by: string | null;
  payer_preset: string;
  sponsor: string | null;
  travellers: number;
  by_origin: Record<string, number>;
  brief: string | null;
};

export type Step = { turn_id?: string; tool: string; summary: string; ok: boolean };
export type ChatMessage = { role: "user" | "assistant"; text: string };

export type QuoteLine = {
  product: "air" | "hotel" | "transfer" | "experience";
  option_id: string;
  description: string;
  travellers: string[];
  amount_paise: number;
  payer_id: string;
  is_topup: boolean;
};

export type Quote = {
  id: string;
  status: string;
  lines: QuoteLine[];
  total_paise: number;
  per_head_paise: number;
  markup_pct: number;
  by_payer: { payer_id: string; payer_name: string; amount_paise: number }[];
  warnings: string[];
};

export type Op = { seq: number; op: string; params: { label?: string }; reversible: boolean };
export type Check = { name: string; ok: boolean; detail: string };
export type Preview = {
  diff: {
    change_id: string;
    trip_id: string;
    kind: string;
    summary: string;
    ops: Op[];
    total_charge_paise: number;
    total_refund_paise: number;
    before: string[];
    after: string[];
    deadlines: { what: string; at: string }[];
  };
  checks: Check[];
  policy: Check[];
  can_approve: boolean;
};

export type GuestLink = {
  kind: "payer" | "household";
  name: string;
  travellers: number | null;
  token: string;
  path: string;
  owed_paise: number;
  paid_paise: number;
};

export type GuestView = {
  kind: "payer" | "household";
  name: string;
  trip: { name: string; destination: string; start_date: string; end_date: string; status: string; agency?: string | null };
  payer: string | null;
  travellers: { name: string; origin: string; pax_type: string; notes: string | null }[];
  quote_id: string | null;
  lines: {
    product: string;
    description: string;
    travellers: number;
    amount_paise: number;
    is_topup: boolean;
    refundable: boolean;
    cancel_by: string | null;
  }[];
  covered_by: { payer: string; amount_paise: number }[];
  owed_paise: number;
  paid_paise: number;
  due_paise: number;
};

export type PayerPreset = { id: string; label: string };

export type ExecStep = {
  seq: number;
  op: string;
  label: string;
  reversible: boolean;
  status: "pending" | "running" | "done" | "failed" | "compensated" | "skipped";
  attempts: number;
};

export type Progress = {
  change_id: string;
  status: string;
  finished: boolean;
  kind: string;
  summary: string | null;
  total_charge_paise: number;
  total_refund_paise: number;
  steps: ExecStep[];
  counts: Record<string, number>;
  ledger: { payer_id: string; kind: string; amount_paise: number; description: string }[];
};

// Read models from /views (shaped for these screens; the API owns every number in them).
export type Stage = "brief" | "quoted" | "approve" | "booked" | "disrupted" | "cancelled";

export type ChangeRow = {
  change_id: string;
  status: string;
  kind: string;
  summary: string | null;
  total_charge_paise: number;
  proposed_by: string;
  steps: number;
  at: string;
};

export type Disruption = { booking_id: string; pnr: string; flight: string; route: string; date: string; travellers: number };

export type TripCard = {
  trip_id: string;
  name: string;
  kind: string;
  status: string;
  stage: Stage;
  next_step: string;
  version: number;
  agency: string | null;
  destination: string;
  destination_name: string;
  start_date: string;
  end_date: string;
  must_arrive_by: string | null;
  travellers: number;
  origins: { code: string; city: string; count: number }[];
  quote_total_paise: number | null;
  per_head_paise: number | null;
  budget_per_head_paise: number | null;
  open_change: {
    change_id: string;
    status: string;
    kind: string;
    summary: string | null;
    total_charge_paise: number;
    total_refund_paise: number;
  } | null;
  booked_paise: number;
  disruptions: Disruption[];
  changes: ChangeRow[];
};

export type Activity = {
  at: string;
  actor: string;
  action: string;
  label: string;
  text: string | null;
  trip_id: string | null;
  change_id: string | null;
  ok: boolean;
};

export type Overview = {
  kpis: {
    trips: number;
    travellers: number;
    quoted_paise: number;
    awaiting_count: number;
    awaiting_paise: number;
    booked_paise: number;
    booked_trips: number;
    disruptions: number;
    watched_pnrs: number;
  };
  trips: TripCard[];
  approvals: (TripCard["open_change"] & { trip_id: string; trip: string })[];
  activity: Activity[];
};

export type FlightOpt = {
  option_id: string;
  origin: string;
  destination: string;
  airline: string;
  flight_number: string;
  departs_at: string;
  arrives_at: string;
  is_lcc: boolean;
  can_hold: boolean;
  per_pax_paise: number;
  cancellation: string | null;
  pax: number;
  pnrs: number;
  amount_paise: number;
};

export type HotelOpt = {
  option_id: string;
  hotel_name: string;
  stars: number;
  area: string;
  room_name: string;
  rooms: number;
  nights: number;
  meal: string | null;
  refundable: boolean;
  cancel_by: string | null;
  notes: string | null;
  per_room_night_paise: number;
  amount_paise: number;
  travellers: number;
  topup_paise: number;
};

export type TransferOpt = {
  option_id: string;
  service_date: string;
  vehicle: string;
  vehicles: number;
  max_pax: number;
  cancellation: string | null;
  amount_paise: number;
};

export type ExperienceOpt = {
  option_id: string;
  name: string;
  service_date: string;
  starts: string;
  travellers: number;
  amount_paise: number;
};

export type Plan = {
  trip: TripCard;
  quote: {
    id: string;
    status: string;
    total_paise: number;
    per_head_paise: number;
    markup_pct: number;
    markup_paise: number;
    supplier_total_paise: number;
    by_payer: { payer_id: string; payer_name: string; amount_paise: number }[];
    warnings: string[];
    created_at: string;
  } | null;
  groups: { origin: string; city: string; count: number; outbound: FlightOpt | null; return: FlightOpt | null; amount_paise: number }[];
  hotels: HotelOpt[];
  transfers: TransferOpt[];
  experiences: ExperienceOpt[];
  considered: { air: number; hotel: number; transfer: number; experience: number };
};

export type TripDetail = Trip & {
  kind: string;
  version: number;
  traveller_list: { id: string; name: string; origin: string; household: string | null; pax_type: string; pays_own: boolean; status: string }[];
  notes: string[];
  pays_own: string[];
};
