// Display helpers. Amounts arrive as integer paise from the API; these only format them.

export const CITY: Record<string, string> = {
  BOM: "Mumbai", DEL: "Delhi", BLR: "Bengaluru", MAA: "Chennai", HYD: "Hyderabad", CCU: "Kolkata",
  PNQ: "Pune", AMD: "Ahmedabad", JAI: "Jaipur", GOI: "Goa", UDR: "Udaipur", COK: "Kochi",
};

export function inr(paise: number | null | undefined): string {
  if (paise == null) return "—";
  return "₹" + Math.round(paise / 100).toLocaleString("en-IN");
}

/** ₹6.39L / ₹45.2K style, for KPI tiles. */
export function inrShort(paise: number | null | undefined): string {
  if (paise == null) return "—";
  const r = paise / 100;
  if (r >= 1e7) return `₹${(r / 1e7).toFixed(2)}Cr`;
  if (r >= 1e5) return `₹${(r / 1e5).toFixed(2)}L`;
  if (r >= 1e3) return `₹${(r / 1e3).toFixed(1)}K`;
  return `₹${Math.round(r)}`;
}

export function day(iso: string | null | undefined, opts: Intl.DateTimeFormatOptions = { day: "numeric", month: "short" }) {
  if (!iso) return "—";
  return new Date(iso.length === 10 ? iso + "T00:00:00" : iso).toLocaleDateString("en-IN", opts);
}

export function time(iso: string | null | undefined) {
  if (!iso) return "—";
  return iso.slice(11, 16);
}

export function dateRange(a: string, b: string) {
  const s = new Date(a + "T00:00:00");
  const e = new Date(b + "T00:00:00");
  const sameMonth = s.getMonth() === e.getMonth();
  const left = s.toLocaleDateString("en-IN", { day: "numeric", ...(sameMonth ? {} : { month: "short" }) });
  return `${left} – ${e.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}`;
}

export function nights(a: string, b: string) {
  return Math.round((+new Date(b) - +new Date(a)) / 86400000);
}

export function ago(iso: string | null | undefined, now = Date.now()) {
  if (!iso) return "";
  const t = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z").getTime();
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

export function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("");
}

export function minutesBetween(a: string, b: string) {
  return Math.round((+new Date(b) - +new Date(a)) / 60000);
}

export function hm(mins: number) {
  const h = Math.floor(Math.abs(mins) / 60);
  const m = Math.abs(mins) % 60;
  return h ? `${h}h ${m ? `${m}m` : ""}`.trim() : `${m}m`;
}

export const KIND_LABEL: Record<string, string> = {
  corporate_offsite: "Corporate offsite",
  wedding: "Wedding",
  school: "School trip",
  pilgrimage: "Pilgrimage",
};

/** Strip internal ids (chg_…, q_…) from server text so people read plain sentences. */
export function tidy(text: string | null | undefined): string {
  if (!text) return "";
  return text
    .replace(/^Book quote q_[0-9a-z]+ for/i, "Book the quoted trip for")
    .replace(/\s?\b(?:chg|q|bk|gl|trp)_[0-9a-z_]+\b/gi, "")
    .replace(/\s+([,.;:])/g, "$1")
    .trim();
}
