# Builder 2: copilot, trip page, guest link, seeds

You own `services/api/grouppilot/copilot/`, `services/api/grouppilot/trips/`, `services/api/tests/copilot/`,
`services/api/tests/trips/`, `web/` and `seeds/`. PR titles start with `[copilot]`. Read `CLAUDE.md` first.

Deep 2 of the pitch is yours: one conversational copilot for brief, itinerary, refine, change, disrupt and
refund, all through the same tool layer, with every step shown on screen.

## What already exists
- `copilot/live.py`: manual Claude loop (Opus 5.5, adaptive thinking, effort, server-side fallbacks, refusal
  handling, cost recorded per call). `copilot/scripted.py`: the same tools in a fixed order, no model.
- Tools: `get_trip`, `search_flights`, `search_hotels`, `search_transfers`, `build_quote`, `get_quote`,
  `propose_booking`. Payer rules are in `tools/quote.py payer_for`.
- `web/`: a trip page with the brief, chat with steps, the quote by payer, and the change preview with Approve.

## 9 to 10 Dec: live copilot on both trips
- Run the live copilot with a real key on Zenith and Udaipur. Tune `copilot/prompt.py` until it plans the same
  quality as the scripted plan: return flights, a hotel with a hall, transfers per arriving flight, warnings
  read out, the budget compared.
- Stream steps to the page as they happen (server-sent events from a new route in `copilot/routes.py`).
- Refine turns: "move the Delhi group to the Air India flight", "add a single-room top-up for Priya".
- Done when: tests in `tests/copilot/` run a recorded live conversation against a fake client.

## 11 to 13 Dec: guest link and who pays
- Guest link per household: `GET /guest/{token}` shows their travellers, their lines and what they owe;
  `POST /guest/{token}/pay` records a mock payment. Page at `web/app/guest/[token]`.
- Who-pays presets on the trip page (one payer, each pays own, sponsor plus top-ups); switching rebuilds the quote.
- Change preview and approval on the trip page, then the execution progress view (polls the change's steps).

## 14 to 15 Dec (gate): disruption on screen
The copilot handles "the 05:50 Delhi flight is cancelled": calls Builder 1's disruption tool, explains the
options, and shows the cascade (airline request pending, rebooking, protected hotel nights and transfers, refund
trail) for approval.

## 16 to 18 Dec
Fifteen recorded conversations as a regression suite, polish for the video, and the demo script in the README.
