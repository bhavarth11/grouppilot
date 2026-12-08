// Thin client for the GroupPilot API. Types mirror contracts/*.schema.json (the lead owns those).
export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${API}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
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
  product: "air" | "hotel" | "transfer";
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
  trip: { name: string; destination: string; start_date: string; end_date: string; status: string };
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
  summary: string | null;
  total_charge_paise: number;
  steps: ExecStep[];
  counts: Record<string, number>;
  ledger: { payer_id: string; kind: string; amount_paise: number; description: string }[];
};
