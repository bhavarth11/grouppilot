# GroupPilot

A group travel copilot for TBO agencies. The agent pastes a client's brief; the copilot plans flights from
every city, hotels and transfers through TBO, splits the bill by who pays, and proposes the booking. Nothing
books until the agent approves an exact diff and rupee total, and execution runs reversible steps first so a
late failure rolls back cleanly.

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

Open the app and click **Start here**. The guided demo walks through the real app in 13 steps, and each step
can do itself or wait for you to click:

1. **The desk.** Every open group trip, its stage and the one thing it needs next.
2. **The brief.** Zenith Pharma's HR email: 28 people from Mumbai, Bengaluru and Delhi, company pays, two
   spouses pay their own way, everyone lands by 2 pm.
3. **Plan.** The copilot searches flights out and back from each city, a 4-star hotel with a hall, and
   transfers, then builds one quote split by payer and checked against the ₹32,000 a head budget.
4. **Propose.** "Book it" turns the quote into one change. Nothing books yet.
5. **Approve.** The review shows every step in order, the exact total and the checks. Approval happens only
   here, and signs that exact plan.
6. **Book.** Reversible steps run first (fare and price re-checks, hotel and transfer bookings), low-cost
   tickets last, and the page shows each step as it finishes.
7. **Disruption.** IndiGo cancels 6E 2134. The copilot finds it, proposes a rebooking that still lands before
   kickoff, with refunds, and it is approved and booked the same way.

The **What if…?** menu (and **Show me** on the overview) replays the hard cases live: TBO rejecting a ticket
halfway through (everything already booked is undone), a booking that times out after TBO took it (no
double booking), and an airline cancellation. The demo bar at the bottom resets everything between takes;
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
