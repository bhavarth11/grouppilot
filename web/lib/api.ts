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
    summary: string;
    ops: Op[];
    total_charge_paise: number;
    deadlines: { what: string; at: string }[];
  };
  checks: Check[];
  policy: Check[];
  can_approve: boolean;
};
