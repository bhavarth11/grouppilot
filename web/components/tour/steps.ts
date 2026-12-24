// The guided demo: one story through the real app, step by step. Each step points at one element
// (data-tour="…"), says what to notice, and can do the step for you. Nothing here is faked: "Do it for me" sends
// the same message or presses the same button a person would, and the step ends when the app says it happened.

import { api, type Plan } from "@/lib/api";
import { emit } from "@/lib/bus";

export const ZENITH = "trp_zenith_goa";
export const UDAIPUR = "trp_udaipur_wedding";
export const MOVE_ASK = "Zenith's CEO can't make the 14th. Can we push the offsite by a week? What does each option cost?";

export type TourStep = {
  id: string;
  chapter: string;
  title: string;
  body: string;
  behind?: string;
  route: string;
  target: string;
  doLabel?: string;
  doIt?: () => Promise<void> | void;
  /** Bus event that completes the step, whether "Do it for me" or the person did it. */
  waitFor?: string;
  /** Ask the person to click the highlighted control themselves. */
  clickHint?: string;
  /** Runs when the step opens, to set the page up for it (e.g. close the review drawer). */
  onEnter?: () => void;
};

export const STEPS: TourStep[] = [
  {
    id: "desk",
    chapter: "The desk",
    title: "This is Farah's group desk",
    body: "Farah runs the group desk for two TBO agencies. Every open group trip sits here with its stage and the one thing it needs next. Zenith Pharma's HR team has just sent a brief.",
    behind: "The numbers on this page come from live calls to TBO's Air, Hotel and Transfer APIs (a faithful mock for this demo).",
    route: "/",
    target: `trip-row-${ZENITH}`,
    doLabel: "Open the Zenith trip",
    doIt: () => emit("cmd:navigate", `/trips/${ZENITH}`),
    waitFor: `route:/trips/${ZENITH}`,
    clickHint: "Click the Zenith row.",
  },
  {
    id: "brief",
    chapter: "The brief",
    title: "The brief arrives as a plain email",
    body: "28 people from Mumbai, Bengaluru and Delhi. Everyone must land by 2 pm for a 3 pm kickoff. The company pays the basics; anyone who wants a single room tops up. Budget about ₹32,000 a head.",
    behind: "GroupPilot has already turned it into a trip: 28 travellers in 26 households, 3 payers, and a must-arrive-by time it will check every flight against.",
    route: `/trips/${ZENITH}`,
    target: "brief",
  },
  {
    id: "plan",
    chapter: "Plan",
    title: "Ask the copilot to plan it",
    body: "One sentence. The copilot searches every city both ways, the hotels and the transfers, then builds a priced quote and explains its picks.",
    behind: "Prices only ever come from TBO search results. The copilot can read and propose, never book, and it never types a price.",
    route: `/trips/${ZENITH}`,
    target: "chip-plan",
    doLabel: "Plan it",
    doIt: () => emit("cmd:send", "Plan this from the brief"),
    waitFor: "plan-ready",
    clickHint: "Click “Plan this from the brief”.",
  },
  {
    id: "quote",
    chapter: "Quote",
    title: "A quote Farah can defend",
    body: "₹22,805 a head against the ₹32,000 budget, and every city lands before 2 pm. Low-cost fares are flagged: they can't be held, so they're paid for last.",
    behind: "TBO books at most 9 travellers to one PNR, so Mumbai's 12 split into two PNRs on their own. That's a rule, not a suggestion.",
    route: `/trips/${ZENITH}`,
    target: "plan-summary",
  },
  {
    id: "book",
    chapter: "Propose",
    title: "Say “book it”. Nothing is booked yet.",
    body: "The copilot turns the quote into one change for a person to approve. It can't approve or book anything itself.",
    route: `/trips/${ZENITH}`,
    target: "chip-book",
    doLabel: "Book it",
    doIt: () => emit("cmd:send", "Book it"),
    waitFor: "change-proposed",
    clickHint: "Click “Book it”.",
  },
  {
    id: "review",
    chapter: "Review",
    title: "See exactly what will happen",
    body: "Every step in order, with the reversible ones first: hold the hotel and re-price every fare before any money moves. Tickets that can't be undone come last.",
    behind: "Before approval, GroupPilot re-checks prices with TBO and checks the plan against the agency's policy file.",
    route: `/trips/${ZENITH}`,
    target: "review-button",
    doLabel: "Open the review",
    doIt: () => emit("cmd:open-review"),
    waitFor: "review-open",
    clickHint: "Click “Review and approve”.",
  },
  {
    id: "approve",
    chapter: "Approve",
    title: "Approve here, and only here",
    body: "Approval happens in GroupPilot, never in a chat or a bot. It signs this exact plan, its total and the trip's version: if anything changes, it has to be approved again.",
    route: `/trips/${ZENITH}`,
    target: "approve-button",
    doLabel: "Approve and book",
    doIt: () => emit("cmd:approve"),
    waitFor: "executed",
    clickHint: "Click “Approve and book”.",
  },
  {
    id: "booked",
    chapter: "Booked",
    title: "Booked, step by step, on the record",
    body: "Each step ran against TBO in order and is in the audit log. If one had failed, everything already done would be undone in reverse and nobody charged.",
    behind: "If TBO times out after taking a booking, GroupPilot checks with TBO before retrying, so nothing is booked twice.",
    route: `/trips/${ZENITH}`,
    target: "exec-timeline",
  },
  {
    id: "plans-changed",
    chapter: "Plans change",
    title: "Weeks later, the client's plans change",
    body: "Zenith's HR writes: the CEO can't make the 14th. Can the offsite move a week, and what does each option cost? Changes like this are the everyday work after a group trip is booked.",
    route: `/trips/${ZENITH}`,
    target: "copilot",
    onEnter: () => emit("cmd:close-review"),
    doLabel: "Ask the copilot",
    doIt: () => emit("cmd:send", MOVE_ASK),
    waitFor: "moves-ready",
  },
  {
    id: "letting-go",
    chapter: "Plans change",
    title: "First: what does letting go cost?",
    body: "The copilot asked TBO what cancelling each booking costs today. The airline fare rules charge per ticket; the hotel and transfers are still inside their free-cancellation window.",
    behind: "Flights come from TBO's GetCancellationCharges for every PNR. The hotel charge is read from the cancellation policy it was sold with. Nothing has been cancelled.",
    route: `/trips/${ZENITH}`,
    target: "move-cost",
  },
  {
    id: "compare",
    chapter: "Plans change",
    title: "Three options, side by side",
    body: "Each option shows the new price, the difference from what was paid, the cancellation charges, the extra to pay, and the per-head cost against the ₹32,000 budget. Flights and hotels are searched again on TBO for the new dates, and each card lists what the group could do on day one.",
    behind: "One option keeps the same hotel a week later, one swaps to a hotel with meeting rooms, and one moves two weeks. The options are set in the agency's policy file.",
    route: `/trips/${ZENITH}`,
    target: "move-options",
  },
  {
    id: "pick",
    chapter: "Plans change",
    title: "Pick one. Nothing changes yet.",
    body: "Choosing an option turns it into one change for Farah to approve: book the new trip, cancel the old bookings, refund each payer, and charge the cancellation fees to Zenith.",
    route: `/trips/${ZENITH}`,
    target: "move-pick",
    doLabel: "Choose the cheapest",
    doIt: () => document.querySelector<HTMLButtonElement>('[data-tour="move-pick"]')?.click(),
    waitFor: "change-proposed",
    clickHint: "Click the highlighted option.",
  },
  {
    id: "move-review",
    chapter: "Plans change",
    title: "New trip first, old bookings last",
    body: "TBO can't amend a booking, so a move is cancel and rebook. The old bookings are cancelled only after all the new flights, rooms and transfers are booked. If the new trip can't be booked, the original stays in place.",
    route: `/trips/${ZENITH}`,
    target: "review-button",
    doLabel: "Open the review",
    doIt: () => emit("cmd:open-review"),
    waitFor: "review-open",
  },
  {
    id: "move-approve",
    chapter: "Plans change",
    title: "One approval moves 28 people",
    body: "Refunds to every payer, new charges under the same payer rules, and the cancellation charges on Zenith, who asked for the change. Farah approves once.",
    behind: "Old tickets go to the airline as change requests and show as pending until the airline works them, exactly as TBO does it.",
    route: `/trips/${ZENITH}`,
    target: "approve-button",
    doLabel: "Approve the change",
    doIt: () => emit("cmd:approve"),
    waitFor: "executed",
    clickHint: "Click “Approve the change”.",
  },
  {
    id: "moved",
    chapter: "Moved",
    title: "Moved, step by step, on the record",
    body: "New tickets issued, new rooms booked, old bookings cancelled, and the trip's dates moved. Every step ran against TBO in order and is in the audit log.",
    route: `/trips/${ZENITH}`,
    target: "exec-timeline",
  },
  {
    id: "end",
    chapter: "Done",
    title: "That's GroupPilot",
    body: "A brief in, a defensible quote out, one approval to book 28 people safely, and the copilot handles what changes after booking. Try the what-ifs, such as an airline cancelling a flight, or explore on your own.",
    route: `/trips/${ZENITH}`,
    target: "whatifs",
    onEnter: () => emit("cmd:close-review"),
  },
];

export type WhatIf = { id: string; label: string; detail: string; run: () => Promise<string> };

/** Questions a judge might ask, each answered by doing it in the app. */
export const WHAT_IFS: WhatIf[] = [
  {
    id: "rollback",
    label: "TBO fails halfway through a booking",
    detail: "Plans the Udaipur wedding, books it, and makes TBO reject the first ticket. Watch everything already done get undone.",
    run: async () => {
      await api("/demo/fail-next", { method: "POST", body: JSON.stringify({ endpoint: "Air.Ticket", mode: "sold_out", times: 1 }) });
      return `/trips/${UDAIPUR}?whatif=rollback`;
    },
  },
  {
    id: "timeout",
    label: "TBO times out after taking the booking",
    detail: "The hotel booking succeeds at TBO but the reply never arrives. GroupPilot checks with TBO before retrying, so it isn't booked twice.",
    run: async () => {
      await api("/demo/fail-next", { method: "POST", body: JSON.stringify({ endpoint: "Hotel.Book", mode: "timeout_after_commit", times: 1 }) });
      return `/trips/${UDAIPUR}?whatif=timeout`;
    },
  },
  {
    id: "disruption",
    label: "An airline cancels a booked flight",
    detail: "Cancels a booked IndiGo flight on TBO. Book the Zenith trip first, then ask the copilot what to do.",
    run: async () => {
      // Whichever flight is booked now: the trip may have moved to new dates in the walkthrough.
      const plan = await api<Plan>(`/views/trips/${ZENITH}/plan`);
      const legs = plan.groups.map((g) => g.outbound).filter((f): f is NonNullable<typeof f> => !!f);
      const f = legs.find((x) => x.airline === "6E") ?? legs[0];
      const body = f
        ? { airline: f.airline, number: f.flight_number, date: f.departs_at.slice(0, 10) }
        : { airline: "6E", number: "2134", date: "2027-01-14" };
      await api("/demo/cancel-flight", { method: "POST", body: JSON.stringify(body) });
      emit("flight-cancelled");
      return `/disruptions`;
    },
  },
];
