// The guided demo: one story through the real app, step by step. Each step points at one element
// (data-tour="…"), says what to notice, and can do the step for you. Nothing here is faked: "Do it for me" sends
// the same message or presses the same button a person would, and the step ends when the app says it happened.

import { api } from "@/lib/api";
import { emit } from "@/lib/bus";

export const ZENITH = "trp_zenith_goa";
export const UDAIPUR = "trp_udaipur_wedding";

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
    id: "payers",
    chapter: "Who pays",
    title: "Who pays what, split for you",
    body: "Zenith pays flights, twin rooms and transfers. The two spouses pay their own share, so their households get their own bill and their own guest link to pay from.",
    route: `/trips/${ZENITH}`,
    target: "payers",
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
    id: "disrupt",
    chapter: "Disruption",
    title: "Weeks later, IndiGo cancels 6E 2134",
    body: "The Delhi group's flight is gone. The copilot finds it on TBO, picks the best flight that still lands before kickoff, keeps the hotel, and works out each payer's refund.",
    route: `/trips/${ZENITH}`,
    target: "copilot",
    onEnter: () => emit("cmd:close-review"),
    doLabel: "Cancel the flight",
    doIt: async () => {
      await api("/demo/cancel-flight", { method: "POST", body: JSON.stringify({ airline: "6E", number: "2134", date: "2027-01-14" }) });
      emit("flight-cancelled");
      emit("cmd:send", "IndiGo cancelled 6E 2134. What do we do?");
    },
    waitFor: "change-proposed",
  },
  {
    id: "rebook",
    chapter: "Rebook",
    title: "One more approval, and they're rebooked",
    body: "Refunds for the cancelled tickets, new fares for the new flight, hotel nights kept. Same review, same approval, same safety.",
    route: `/trips/${ZENITH}`,
    target: "review-button",
    doLabel: "Review the rebooking",
    doIt: () => emit("cmd:open-review"),
    waitFor: "review-open",
  },
  {
    id: "rebook-approve",
    chapter: "Rebook",
    title: "Refund first, then the new tickets",
    body: "The airline refund and the new fares are one change with one total. Approve it and the Delhi group is on QP 1402, landing 13:20, before the 2 pm cut-off.",
    behind: "Fewer steps can be undone here: refunds and tickets are final, so GroupPilot re-checks the new fare first and runs the final steps last.",
    route: `/trips/${ZENITH}`,
    target: "approve-button",
    doLabel: "Approve the rebooking",
    doIt: () => emit("cmd:approve"),
    waitFor: "executed",
    clickHint: "Click “Approve and book”.",
  },
  {
    id: "end",
    chapter: "Done",
    title: "That's GroupPilot",
    body: "A brief in, a defensible quote out, one approval to book 28 people safely, and a copilot that handles the disruption. Try the what-ifs, or explore on your own.",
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
    detail: "Cancels IndiGo 6E 2134 on TBO. Book the Zenith trip first, then ask the copilot what to do.",
    run: async () => {
      await api("/demo/cancel-flight", { method: "POST", body: JSON.stringify({ airline: "6E", number: "2134", date: "2027-01-14" }) });
      emit("flight-cancelled");
      return `/disruptions`;
    },
  },
];
