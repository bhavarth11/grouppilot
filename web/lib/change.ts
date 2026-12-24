// Words and money for each kind of change, so every screen describes it the same way.
import { inr } from "@/lib/format";

type Sums = { total_charge_paise: number; total_refund_paise: number };

const COPY: Record<string, { ready: string; review: string; running: string; done: string; order: string; approve: string }> = {
  move_trip: {
    ready: "Change of plans", review: "Review the change of plans", running: "Changing the trip on TBO", done: "Trip moved", approve: "Approve the change",
    order: "The new trip is booked first. The old bookings are cancelled only once all of it is in place.",
  },
  remove_traveller: {
    ready: "Drop-outs", review: "Review the drop-outs", running: "Updating the bookings on TBO", done: "Travellers taken off", approve: "Approve the change",
    order: "Any new rooms are booked first. Only the tickets and rooms of the people leaving are cancelled.",
  },
  add_traveller: {
    ready: "Late joiners", review: "Review the late joiners", running: "Booking them in on TBO", done: "Travellers added", approve: "Book them in",
    order: "Only the new people's seats, room and transfer are booked. If a booking fails, GroupPilot undoes what it can and lists the rest for you.",
  },
  cancel_trip: {
    ready: "Cancellation", review: "Review the cancellation", running: "Cancelling on TBO", done: "Trip cancelled", approve: "Cancel the trip",
    order: "Each booking is cancelled by the rules it was sold with. If TBO refuses one, the rest still go ahead and it is listed for you.",
  },
  add_experience: {
    ready: "Experience", review: "Review the experience", running: "Booking it", done: "Experience added", approve: "Book it",
    order: "Only the experience is booked. The rest of the trip isn't touched.",
  },
  modify: {
    ready: "Name correction", review: "Review the name correction", running: "Asking the airline", done: "Requests sent to the airline", approve: "Send to the airline",
    order: "One reissue request per ticket. The ticket stays valid as it is until the airline answers.",
  },
};

/** Null for a first booking or a rebooking, which have their own words. */
export function changeCopy(kind: string) {
  return COPY[kind] ?? null;
}

/** Drop-outs and cancellations: a refund with charges taken off it, so screens name the gross and the net. */
export function refundLessCharges(kind: string) {
  return kind === "remove_traveller" || kind === "cancel_trip";
}

const rupees = (paise: number) => Math.round(paise / 100) * 100;

/** Charges less refunds, from the two figures as shown on screen, so the three always add up. */
export function net(c: Sums) {
  return rupees(c.total_charge_paise) - rupees(c.total_refund_paise);
}

/** " · ₹12,806 back", or nothing when no money moves (the airline sets any reissue fee later). */
export function netText(c: Sums): string {
  const n = net(c);
  return n > 0 ? ` · ${inr(n)} net to pay` : n < 0 ? ` · ${inr(-n)} back` : "";
}
