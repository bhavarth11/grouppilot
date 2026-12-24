// Server-sent events from POST /trips/{id}/copilot/stream. EventSource only does GET, so this reads the
// response body and splits it into events itself.
import { API, errorText, type Step } from "@/lib/api";
import { stateHeaders } from "@/lib/demoState";

export type TurnEvent =
  | { event: "start"; data: { turn_id: string; mode: string } }
  | { event: "thinking"; data: { call: number } }
  | { event: "note"; data: { text: string } }
  | { event: "tool_start"; data: { tool: string; input: Record<string, unknown> } }
  | { event: "step"; data: Step }
  | { event: "fallback"; data: { reason: string } }
  | { event: "reply"; data: { turn_id: string; mode: string; reply: string; steps: Step[] } }
  | { event: "error"; data: { detail: string } };

export async function streamTurn(tripId: string, text: string, onEvent: (e: TurnEvent) => void): Promise<void> {
  const sync = stateHeaders("POST", `/trips/${tripId}/copilot/stream`);
  const r = await fetch(`${API}/trips/${tripId}/copilot/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...sync.headers },
    body: JSON.stringify({ text }),
    cache: "no-store",
  });
  if (!r.ok || !r.body) {
    const body = await r.text();
    sync.done(r);
    throw new Error(errorText(r.status, body));
  }
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let cut: number;
    while ((cut = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      let event = "message";
      let data = "";
      for (const line of chunk.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) onEvent({ event, data: JSON.parse(data) } as TurnEvent);
    }
  }
  // The stream ends only once the server has saved the state this turn created.
  sync.done(r);
}

// What a tool is doing, in words, while it runs.
export function toolLabel(tool: string, input: Record<string, unknown>): string {
  const i = input as Record<string, string | number | undefined>;
  switch (tool) {
    case "get_trip":
      return "Reading the trip";
    case "search_flights":
      return `Searching flights ${i.origin} to ${i.destination} for ${i.pax}`;
    case "search_hotels":
      return `Searching hotels for ${i.rooms} room${i.rooms === 1 ? "" : "s"}`;
    case "search_experiences":
      return `Looking for things to do for ${i.pax} on ${i.date}`;
    case "propose_join_travellers":
      return "Finding seats, a room and a transfer for the people joining";
    case "propose_experience":
      return "Pricing it for the whole group and proposing it";
    case "search_transfers":
      return `Searching transfers for ${i.pax} on ${i.date}`;
    case "build_quote":
      return "Pricing the quote";
    case "revise_quote":
      return "Re-pricing the quote";
    case "find_travellers":
      return `Looking up ${i.query ?? "travellers"}`;
    case "find_disruptions":
      return "Checking the booked flights with TBO";
    case "propose_rebooking":
      return "Working out the rebooking";
    case "propose_booking":
      return "Preparing the booking for your approval";
    default:
      return tool.replaceAll("_", " ");
  }
}
