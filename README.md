# GroupPilot

A group travel copilot for TBO agencies, built for what happens after a group trip is booked. Plans change:
the client moves the dates, wants another hotel, or an airline cancels a flight. The copilot asks TBO what
letting go of each booking costs, prices the alternatives on TBO, and lays the options side by side. Nothing
changes until the agent approves one exact diff and rupee total. Old bookings are cancelled only after the whole
new trip is booked, so if the new trip can't be booked, the original stays in place.

The same engine plans and books the trip in the first place: the agent pastes a client's brief, and the copilot
plans flights from every city, hotels and transfers through TBO, splits the bill by who pays, and proposes the
booking.

VoyageHack 4.0 (TBO), Round 2 prototype.

## Run it

With Docker (Postgres, mock TBO, API, web):

```bash
docker compose up --build
# open http://localhost:3000
```

Without Docker (needs [uv](https://docs.astral.sh/uv/) and Node 22), in three terminals:

```bash
make setup
make mock     # mock TBO on :8001
make api      # seeds both trips, API on :8000
make web      # trip page on :3000
```

The copilot runs a scripted plan when no `ANTHROPIC_API_KEY` is set, so the demo never depends on the
network. Set the key (see `.env.example`) to run the live Claude copilot over the same tools.

## Demo, as it runs today

Open the app and click **Start here**. The guided demo walks through the real app in 16 steps, and each step
can do itself or wait for you to click. First the trip is booked:

1. **The desk.** Every open group trip, its stage and the one thing it needs next.
2. **The brief.** Zenith Pharma's HR email: 28 people from Mumbai, Bengaluru and Delhi, company pays, two
   spouses pay their own way, everyone lands by 2 pm.
3. **Plan.** The copilot searches flights out and back from each city, a 4-star hotel with a hall, and
   transfers, then builds one quote split by payer and checked against the ₹32,000 a head budget.
4. **Propose, approve, book.** "Book it" turns the quote into one change. The review shows every step in order,
   the exact total and the checks; approval happens only here and signs that exact plan. Reversible steps run
   first, low-cost tickets last.

Then, the main story, **plans change** after booking:

5. **The ask.** Zenith's HR writes: "Our CEO can't make the 14th. Can we push the offsite by a week? What does
   each option cost?"
6. **The cost of letting go.** The copilot asks TBO what cancelling each booking costs today: airline fees per
   ticket from `GetCancellationCharges`, the hotel and transfers from the cancellation policy they were sold
   with. Nothing is cancelled.
7. **Three options, side by side.** A week later at the same hotel, a week later at a cheaper hotel with
   meeting rooms, or two weeks later. Each is priced by a fresh TBO search and shows the new total, the
   difference from what was paid, the cancellation charges, the extra to pay, the per-head cost against the
   budget, and whether everyone still lands before kickoff. The options come from `policy/policy.yaml`.
8. **Pick, review, approve.** Choosing an option (a click, or "go with option 2" in chat) turns it into one
   change: book the new flights, rooms and transfers first, then cancel the old bookings, refund each payer
   what they paid, charge them the new trip under the same payer rules, and put the cancellation charges on
   Zenith, which asked for the change.
9. **Moved.** Each step runs against TBO in order. TBO has no amend call, so a move is cancel and rebook; old
   tickets go to the airline as change requests and show as pending until the airline works them.

**Other everyday changes** work on the same booked trip, from the copilot's suggestions or your own words. Each asks
TBO what it costs today and ends as one change to approve:

- **People drop out.** "Pooja Shetty and Nikhil Patil have dropped out." Only their tickets are cancelled (a partial
  change request per PNR). A smaller room booking is made before the old one is cancelled, or the rooms are kept if
  the hotel can't sell the smaller booking or cancelling is no longer free. Nobody else's bill goes up.
- **People join late.** "Isha Kapoor and Dev Malhotra are joining late from Mumbai." They get seats on their city's
  group flights at today's fare, a room (or one already paid for and empty) and a transfer if the group's vehicle is
  full. Nobody else's bookings or bill change.
- **The client cancels everything.** Every booking is cancelled by the rules it was sold with, and each payer's refund
  is worked out before anyone approves.
- **They want something to do.** "Any experiences for the whole group on the first evening?" lists what has room for
  everyone, then "add the sunset cruise" books it for the group. When the trip moves, a booked experience moves with it
  if there is room that day, and each date option shows what else is on.
- **A name is wrong.** Each ticket goes to the airline as a reissue request, which the airline decides and prices.

If TBO refuses to cancel an old booking during one of these, the rest still goes ahead and that booking is listed for
the agent to finish by hand.

The **What if…?** menu (and **Show me** on the overview) replays the hard cases live: TBO rejecting a ticket
halfway through (everything already booked is undone), a booking that times out after TBO took it (no
double booking), and an airline cancelling a booked flight, where the copilot proposes a rebooking that still
lands before kickoff, with refunds. The demo bar at the bottom resets everything between takes;
`make demo` does the same from the terminal.

## Deploy the demo to Vercel

`scripts/build_vercel.sh /tmp/gp-deploy` assembles one deploy folder: the Next.js app and a single Python
function that serves the API under `/api` with the mock TBO in-process and SQLite in `/tmp`
(`deploy/vercel/`). Then `cd /tmp/gp-deploy && vercel deploy --prod --project grouppilot`.

Vercel can answer one visitor from several function instances, each with its own memory.
`deploy/vercel/statesync.py` keeps a demo together: the browser sends the version of the state it last saw,
every write saves a small snapshot (about 40 KB) to a private Vercel Blob store, and an instance that is
behind loads it first. It needs a Blob store connected to the project (`BLOB_READ_WRITE_TOKEN`); without
one, each instance keeps its own state. Local runs don't use it.

## What is real and what is mocked

| Part | Status |
|---|---|
| TBO Air (Authenticate, Search, FareQuote) | Mock that mirrors TBO's paths and fields, and its limits: 9 passengers a search, at most 9 seats shown, low-cost fares can't be held, TraceId lasts 15 minutes |
| TBO Air (Book, Ticket, GetBookingDetails, ReleasePNR, cancellation charges, change requests) | Mock on TBO's paths: Book holds full-service fares only, LCC books and tickets in one call, seats sell out, holds expire at LastTicketDate, change requests move through pending to done |
| TBO Hotel (code list, details, search, PreBook) | Mock that mirrors TBO's paths and fields; PreBook can move the price |
| TBO Hotel (Book, BookingDetail, Cancel) | Mock on TBO's paths, with cancel charges by each rate's policy |
| Transfers | Our own API shape (`/TransferAPI/*`), not TBO's |
| Experiences | Our own API shape (`/ExperienceAPI/*`) and a small made-up catalogue for Goa and Udaipur, not TBO's |
| `/sim/*` | Our demo controls: clock, failure switches, price moves, flight cancellations |
| GST on hotel rooms | Modelled as 5% up to ₹7,500 a night, 18% above |
| Payments | Mock "pay" on the guest link; no money moves |
| Copilot | Live Claude (`claude-opus-5-5`) when a key is set; scripted otherwise |

Switching to TBO's sandbox is a settings change (`TBO_AIR_BASE_URL`, `TBO_HOTEL_BASE_URL`, credentials) once
we have access.

## Layout

```
services/tbo_mock/        mock TBO server (FastAPI)
services/api/grouppilot/
  contracts/              pydantic contracts: trip, quote, change, tool inputs
  core/                   database, models, seed loader, audit log, AI cost meter, policy, money
  adapters/tbo.py         the only code that talks to TBO
  tools/                  the one tool layer: read and propose tools for the copilot, the UI and MCP
  copilot/                live Claude loop and scripted fallback
  safewrite/              propose, preview, approval token, execute
  trips/, ops/            HTTP routes
web/                      Next.js trip page and guest link
seeds/                    the two demo trips
policy/policy.yaml        rules the safe write layer enforces
contracts/                exported JSON schemas and OpenAPI (CI checks they're current)
```

## Tests

```bash
make lint test
```

CI runs lint, the tests on SQLite and Postgres, a contract export diff, a folder-ownership check on PRs, and
the web build.
