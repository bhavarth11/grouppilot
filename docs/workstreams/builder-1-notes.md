# Builder 1 notes: the safe write layer, for the video and the deck

GroupPilot never books on its own say-so. A booking is a **change**: an exact diff, an exact rupee total and
a list of steps. An agent approves it in GroupPilot, which issues a token bound to that diff, that total and
the trip version, valid for 15 minutes. Execution then runs the reversible steps first and the pay-now steps
(tickets) last. Each step carries an idempotency key, and every timeout is checked with TBO before any retry.

## The 15 failure scenarios

Every scenario runs twice in CI: on a 12-person change and on the whole Zenith trip (28 travellers from three
cities, 8 PNRs). Tests are in `services/api/tests/reliability/test_scenarios.py`.

| # | What goes wrong | What GroupPilot does | Test |
|---|---|---|---|
| 1 | Nothing: the happy path | Re-prices, books hotel and transfers, tickets every PNR, posts each payer's charges, marks the trip booked | `test_01_happy_path` |
| 2 | The hotel price moves at PreBook | Stops before booking anything and voids the change; the agent re-approves at the new price | `test_02_hotel_price_moves_at_prebook` |
| 3 | A low-cost ticket fails after the hotel is booked | Retries up to the limit, then rolls back: cancels the hotel and transfers, posts no money | `test_03_lcc_ticket_fails_after_hotel_booked` |
| 4 | TBO issues the ticket but the answer times out | Looks the booking up before retrying, finds it, and moves on: no double ticket | `test_04_timeout_after_commit_on_ticket_reconciles` |
| 5 | Someone edits the change after it was approved | Refuses: the token no longer matches the diff | `test_05_token_for_an_edited_diff` |
| 6 | The approval is older than 15 minutes | Refuses: the approval has expired | `test_06_expired_token` |
| 7 | The trip changed after approval | Refuses: the trip version moved | `test_07_trip_changed_after_approval` |
| 8 | The kill switch is on | Nothing executes; proposals and previews still work | `test_08_kill_switch_on` |
| 9 | Execute is sent twice (a double click) | The second call returns the first outcome and sends nothing to TBO | `test_09_same_execute_twice` |
| 10 | The hotel sells out at Book | Rolls back: releases the held PNRs at no charge | `test_10_sold_out_at_book` |
| 11 | A full-service hold expires before ticketing | Ticketing fails cleanly and everything rolls back | `test_11_fsc_hold_expires_before_ticketing` |
| 12 | One PNR tickets, the next fails | Keeps the issued ticket, undoes the rest, posts money only for the 9 kept seats, flags it for the agent | `test_12_partial_pnr_failure` |
| 13 | More rooms than one booking should take (16) | Sends a group desk request instead of booking; nothing goes to TBO for the block | `test_13_group_desk_request` |
| 14 | The rollback itself costs money (inside the hotel's cancellation window) | Cancels anyway and posts the charge to the agency, not the traveller | `test_14_cancel_penalty_on_rollback` |
| 15 | A transfer cancel fails during rollback | Finishes the rest of the rollback and tells the agent exactly what to cancel by hand | `test_15_transfer_cancel_fails_during_rollback` |

Behind these:
- **TBO has no idempotency keys.** Sending Book or Ticket twice makes two bookings, and the mock behaves the
  same way (`test_ticket_retry_without_reconcile_double_books`). So before each write, GroupPilot saves what
  it is about to send. After a timeout or a 5xx it asks TBO (`GetBookingDetails`, `BookingDetail`) whether
  the booking exists, and only retries if it doesn't. The audit log reads "reconciled: already booked" or
  "reconciled: not booked, retrying".
- **Flight cancelled by the airline** (`tests/safewrite/test_disruption.py`): GroupPilot finds the affected
  PNRs and proposes one change. It requests refunds at no charge, rebooks the same travellers on the best
  flight that still lands in time, and keeps the hotel and transfers. It shows each payer's refund and new
  fare before approval.
- **The wedding** (`tests/reliability/test_udaipur.py`) books end to end with children and an infant: dates of
  birth go to TBO, and the infant stays on the same PNR as their parent.

Try them live in the demo with the mock's controls (our own, not TBO's):

```bash
curl -X POST localhost:8001/sim/fail-next -H 'content-type: application/json' \
  -d '{"endpoint": "Air.Ticket", "mode": "timeout_after_commit"}'
# modes: error | timeout_after_commit | price_move (with "amount") | sold_out
curl -X POST localhost:8001/sim/cancel-flight -H 'content-type: application/json' \
  -d '{"airline": "6E", "number": "5317", "date": "2027-01-14"}'
curl localhost:8001/sim/bookings   # what is really booked inside "TBO"
```

## MCP: GroupPilot inside Claude Desktop

The MCP server offers the same tools as the copilot: search, quote, find disruptions, and propose. It has
**no approve and no execute tool**. Every proposal comes back with a link to the trip page, where the agent
approves it.

1. Start the mock and the API as usual (`make mock`, `make api`). The MCP server uses the same database.
   `make mcp` runs it by hand over stdio, which is useful for checking it starts.
2. Open Claude Desktop's config file: Settings, Developer, Edit Config. It is
   `~/Library/Application Support/Claude/claude_desktop_config.json` on macOS and
   `%APPDATA%\Claude\claude_desktop_config.json` on Windows.
3. Add GroupPilot, with the path to your clone:

   ```json
   {
     "mcpServers": {
       "grouppilot": {
         "command": "uv",
         "args": ["--directory", "/path/to/grouppilot", "run", "python", "-m", "grouppilot.mcp"]
       }
     }
   }
   ```

   If Claude Desktop can't find `uv`, put its full path in `command` (run `which uv`).
4. Restart Claude Desktop. GroupPilot's tools appear under the tools icon.
5. Try: "Find flights from Mumbai to Goa on 14 Jan for 12 people on trip trp_zenith_goa", then "Build a quote
   and propose it". Claude returns a change id and an `approve_in_grouppilot` link. Open it, review the steps
   and the total, and approve in GroupPilot.

Every MCP call is logged with actor `bot`, and its proposals show "proposed by bot" on the change.
