# Builder 1: mock TBO write side, safe write layer, policy, MCP

You own `services/tbo_mock/`, `services/api/grouppilot/safewrite/`, `services/api/grouppilot/mcp/`,
`services/api/tests/safewrite/`, `services/api/tests/reliability/` and `policy/`. PR titles start with `[safe]`.
Read `CLAUDE.md` first.

Deep 1 of the pitch is yours: every change gets a diff preview, approval is a token bound to the diff, the
exact rupee total and an expiry, and execution runs reversible steps first and pay-now steps last, with
idempotency and rollback.

## What already exists
- Mock read side: Authenticate, Air Search and FareQuote, Hotel code list, details, Search and PreBook,
  Transfer Search, and `/sim/*` (clock, fail-next, price-move, cancel-flight).
- `safewrite/propose.py` turns a quote into a `ChangeDiff` with ordered ops (see `policy.yaml execution.order`).
- `safewrite/preview.py` runs checks; `safewrite/approve.py` issues the token; `safewrite/token.py` signs and
  verifies it; `safewrite/execute.py` verifies the token and the kill switch, then raises NotImplementedError.

## 9 to 10 Dec: mock write side
Mirror TBO's documented behaviour, and say in a comment where each rule comes from.
- Air `Book`: holds full-service fares only. For a low-cost fare, return TBO's error (LCC is ticketed directly).
- Air `Ticket`: low-cost fares book and ticket in one call with the passenger details; full-service fares
  ticket a held PNR. At most 9 passengers a PNR.
- `GetBookingDetails`, `ReleasePNRRequest`, `SendChangeRequest`, `GetChangeRequestStatus`, `GetCancellationCharges`.
- Hotel `Book`, `BookingDetail`, `Cancel` (charge by the room's cancel policy). Transfer `Book`, `Cancel`.
- Failure switches on every write: `error`, `timeout_after_commit` (commit, then answer with a timeout),
  `price_move`, `sold_out`.
- Done when: tests in `services/tbo_mock/tests/` cover each endpoint and each switch.

## 11 to 13 Dec: safe execution
Implement `safewrite/execute.py` to the contract in its docstring:
- one `ExecutionStep` per op, idempotency key `sha256(change_id:seq:op)`, a done step is never re-run;
- re-price at `hotel.prebook` and `air.farequote`; if the price moved, void the change so the agent re-approves;
- on a timeout, reconcile with `GetBookingDetails` / `BookingDetail` before any retry (TBO has no idempotency
  keys), at most `execution.max_attempts`;
- on failure, compensate done reversible steps in reverse order, then post ledger lines for what really happened;
- bump the trip version when done; audit every step.
- Done when: the 15-scenario reliability suite in `tests/reliability/` passes. Start with: happy path; hotel
  price moves at PreBook; LCC ticket fails after hotel booked (rollback cancels the hotel); timeout after commit
  on Ticket (reconcile, no double ticket); token for an edited diff; expired token; trip changed after approval;
  kill switch on; same execute called twice; sold out at Book; FSC hold expires; partial PNR failure; group desk
  request; cancel penalty on rollback; transfer cancel fails during rollback.

## 14 to 15 Dec (gate): disruption cascade
`/sim/cancel-flight` cancels a flight. Build `safewrite/disruption.py` with fixed rules, no solver: find the
affected travellers, raise the airline change request (pending), list rebooking options, keep the linked hotel
nights and transfers (shift or protect them), and propose one change with a refund trail per payer. Expose it as
a `propose` tool in `safewrite/tools.py`. Builder 2 does the conversation and the screen.

## 16 to 18 Dec: MCP (only if the core runs end to end by 15 Dec)
`grouppilot/mcp/`: an MCP server over the same registry (`registry.REGISTRY`), read and propose tools only.
Approval still happens only in our UI.
