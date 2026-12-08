"""The 15 reliability scenarios for safe execution (docs/workstreams/builder-1-safe-write.md).

Each one drives the real API and the in-process mock TBO, then checks three things: the change's end state,
what is really booked inside the mock, and the money posted to the ledger. Every scenario runs twice: on a
small Mumbai-only change ("mini") and on the whole Zenith trip ("full": 28 travellers, 8 PNRs), the trip the
demo shows.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from safewrite.helpers import approve, make, no_sleep, ops, run

from grouppilot.core import db
from grouppilot.core import models as m
from grouppilot.safewrite import execute as ex
from grouppilot.safewrite import token as tokens
from tbo_mock.state import STATE, FailSwitch


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    no_sleep(monkeypatch)


@pytest.fixture(params=["mini", "full"])
def scale(request) -> str:
    return request.param


def tickets(api, cid: str) -> list[dict]:
    return [o for o in ops(api, cid) if o["op"] == "air.ticket"]


def arm(endpoint: str, mode: str, times: int = 1, amount: int = 0) -> None:
    STATE.fail_switches.append(FailSwitch(endpoint, mode, times, amount))


def live(kind: str) -> list[dict]:
    src = {"air": STATE.bookings, "hotel": STATE.hotel_bookings, "transfer": STATE.transfer_bookings}[kind]
    ok = {"air": ("Hold", "Ticketed"), "hotel": ("Confirmed",), "transfer": ("Confirmed",)}[kind]
    return [b for b in src.values() if b.get("Status", b.get("BookingStatus")) in ok]


def ledger(change_id: str) -> list[m.LineItem]:
    with db.session_scope() as s:
        return s.query(m.LineItem).filter_by(change_id=change_id).all()


def trip_version(trip: str = "trp_zenith_goa") -> int:
    with db.session_scope() as s:
        return s.get(m.Trip, trip).version


def wrap_handler(monkeypatch, op: str, before) -> None:
    """Run `before(call_number)` just before each run of an op's handler."""
    h = ex.HANDLERS[op]
    n = {"i": 0}

    def run(ctx, o, st):
        n["i"] += 1
        before(n["i"])
        return h.run(ctx, o, st)

    monkeypatch.setitem(ex.HANDLERS, op, ex.Handler(run, h.lookup, h.undo))


# 1 ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["lcc", "fsc"])
def test_01_happy_path(api, scale, kind):
    cid = make(api, kind, scale)
    v = trip_version()
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "done", r
    assert all(st["status"] == "done" and st["attempts"] == 1 for st in r["steps"])
    assert trip_version() == v + 1
    pv = api.get(f"/changes/{cid}").json()["diff"]
    assert sum(li.amount_paise for li in ledger(cid)) == pv["total_charge_paise"]
    assert len(live("air")) == len(tickets(api, cid)) and len(live("hotel")) == 1
    seats = sum(len(b["Passengers"]) for b in live("air"))
    assert seats == sum(len(t["params"]["travellers"]) for t in tickets(api, cid))
    assert all(b["Status"] == "Ticketed" for b in live("air"))
    with db.session_scope() as s:
        trip = s.get(m.Trip, "trp_zenith_goa")
        quote = s.get(m.Quote, pv["ops"][-1]["params"]["quote_id"])
        assert trip.status == trip.data["status"] == "booked"
        assert quote.status == quote.data["status"] == "accepted"


# 2 ---------------------------------------------------------------------------------------------------------
def test_02_hotel_price_moves_at_prebook(api, scale):
    cid = make(api, "fsc", scale)
    tok = approve(api, cid)
    arm("Hotel.PreBook", "price_move", amount=2400)
    r = run(api, cid, tok).json()
    assert r["status"] == "voided" and "Re-approve" in r["reason"]
    assert not live("air") and not live("hotel") and not live("transfer")
    assert not ledger(cid)
    assert run(api, cid, tok).json()["repeat"] is True  # a voided change never runs again


# 3 ---------------------------------------------------------------------------------------------------------
def test_03_lcc_ticket_fails_after_hotel_booked(api, scale):
    cid = make(api, "lcc", scale)
    arm("Air.Ticket", "error", times=5)
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "rolled_back", r
    assert not live("hotel") and not live("transfer") and not live("air")
    assert [st["status"] for st in r["steps"] if st["op"] == "hotel.book"] == ["compensated"]
    failed = next(st for st in r["steps"] if st["status"] == "failed")
    assert failed["op"] == "air.ticket" and failed["attempts"] == 3  # policy max_attempts
    assert not ledger(cid)
    with db.session_scope() as s:  # a rollback leaves the trip and quote as they were
        assert s.get(m.Trip, "trp_zenith_goa").status != "booked"
        assert s.get(m.Quote, s.get(m.Change, cid).diff["ops"][-1]["params"]["quote_id"]).status == "draft"


# 4 ---------------------------------------------------------------------------------------------------------
def test_04_timeout_after_commit_on_ticket_reconciles(api, scale):
    cid = make(api, "lcc", scale)
    arm("Air.Ticket", "timeout_after_commit")
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "done", r
    first = next(st for st in r["steps"] if st["op"] == "air.ticket")
    assert first["result"]["reconciled"] is True and first["attempts"] == 1
    assert len(live("air")) == len(tickets(api, cid))  # one booking per PNR: no double ticket


# 5 ---------------------------------------------------------------------------------------------------------
def test_05_token_for_an_edited_diff(api, scale):
    cid = make(api, "lcc", scale)
    tok = approve(api, cid)
    with db.session_scope() as s:
        row = s.get(m.Change, cid)
        d = dict(row.diff)
        d["money"] = [{**d["money"][0], "amount_paise": d["money"][0]["amount_paise"] - 100_000}] + d["money"][1:]
        row.diff = d
    r = run(api, cid, tok)
    assert r.status_code == 409 and "edited" in r.json()["detail"]
    assert not STATE.bookings and not STATE.hotel_bookings


# 6 ---------------------------------------------------------------------------------------------------------
def test_06_expired_token(api, monkeypatch, scale):
    cid = make(api, "lcc", scale)
    tok = approve(api, cid)
    later = tokens._now() + timedelta(minutes=16)
    monkeypatch.setattr(tokens, "_now", lambda: later)
    r = run(api, cid, tok)
    assert r.status_code == 409 and "expired" in r.json()["detail"]
    assert not STATE.hotel_bookings


# 7 ---------------------------------------------------------------------------------------------------------
def test_07_trip_changed_after_approval(api, scale):
    cid = make(api, "lcc", scale)
    tok = approve(api, cid)
    with db.session_scope() as s:
        s.get(m.Trip, "trp_zenith_goa").version += 1
    r = run(api, cid, tok)
    assert r.status_code == 409 and "trip has changed" in r.json()["detail"]
    assert not STATE.hotel_bookings


# 8 ---------------------------------------------------------------------------------------------------------
def test_08_kill_switch_on(api, scale):
    cid = make(api, "lcc", scale)
    tok = approve(api, cid)
    api.post("/ops/kill-switch", json={"enabled": True})
    r = run(api, cid, tok)
    assert r.status_code == 409 and "Kill switch" in r.json()["detail"]
    assert not STATE.hotel_bookings and not STATE.bookings


# 9 ---------------------------------------------------------------------------------------------------------
def test_09_same_execute_twice(api, scale):
    cid = make(api, "lcc", scale)
    tok = approve(api, cid)
    first = run(api, cid, tok).json()
    calls = len(STATE.calls)
    second = run(api, cid, tok).json()
    assert first["status"] == second["status"] == "done" and second["repeat"] is True
    assert len(STATE.calls) == calls  # nothing sent to TBO the second time
    money = api.get(f"/changes/{cid}").json()["diff"]["money"]
    assert len(ledger(cid)) == len(money)  # posted once, not twice


# 10 --------------------------------------------------------------------------------------------------------
def test_10_sold_out_at_book(api, scale):
    cid = make(api, "fsc", scale)
    arm("Hotel.Book", "sold_out")
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "rolled_back", r
    holds = [st for st in r["steps"] if st["op"] == "air.hold"]
    assert holds and all(st["status"] == "compensated" for st in holds)  # the PNR holds were released
    assert not live("air") and not live("hotel")


# 11 --------------------------------------------------------------------------------------------------------
def test_11_fsc_hold_expires_before_ticketing(api, monkeypatch, scale):
    cid = make(api, "fsc", scale)
    tok = approve(api, cid)

    def slow_transfer(_i):  # the transfer step stalls past the fare's LastTicketDate
        b = next(iter(STATE.bookings.values()))
        from datetime import datetime
        STATE.now = datetime.fromisoformat(b["LastTicketDate"]) + timedelta(minutes=1)

    wrap_handler(monkeypatch, "transfer.book", slow_transfer)
    r = run(api, cid, tok).json()
    assert r["status"] == "rolled_back", r
    failed = next(st for st in r["steps"] if st["status"] == "failed")
    assert failed["op"] == "air.ticket" and "not on hold" in failed["result"]["error"]
    assert not live("hotel") and not live("transfer") and not live("air")


# 12 --------------------------------------------------------------------------------------------------------
def test_12_partial_pnr_failure(api, monkeypatch, scale):
    cid = make(api, "lcc", scale)
    tok = approve(api, cid)
    wrap_handler(monkeypatch, "air.ticket", lambda i: arm("Air.Ticket", "sold_out") if i == 2 else None)
    r = run(api, cid, tok).json()
    assert r["status"] == "failed", r  # one PNR is ticketed and can't be undone for free
    assert len(live("air")) == 1 and not live("hotel") and not live("transfer")
    assert any("Kept" in x for x in r["needs_attention"])
    # Money is posted only for the 9 travellers on the kept PNR, from the flight's quote lines.
    kept_ids = set(next(o for o in ops(api, cid) if o["op"] == "air.ticket")["params"]["travellers"])
    with db.session_scope() as s:
        q = s.get(m.Quote, s.get(m.Change, cid).diff["ops"][-1]["params"]["quote_id"]).data
    flight_option = next(o for o in ops(api, cid) if o["op"] == "air.ticket")["params"]["option_id"]
    expected = sum(ln["amount_paise"] * len(set(ln["travellers"]) & kept_ids) // len(ln["travellers"])
                   for ln in q["lines"] if ln["option_id"] == flight_option)
    lines = ledger(cid)
    assert all(li.kind == "charge" for li in lines) and sum(li.amount_paise for li in lines) == expected


# 13 --------------------------------------------------------------------------------------------------------
def test_13_group_desk_request(api, scale):
    cid = make(api, "fsc", scale, hotel=("Sea Breeze Resort Candolim", True, 16, "all"))
    assert "group_desk.request" in [o["op"] for o in ops(api, cid)]
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "done", r
    assert not STATE.hotel_bookings  # nothing sent to TBO for the block: the agent sends the request
    with db.session_scope() as s:
        assert s.query(m.Booking).filter_by(change_id=cid, status="requested").count() == 1


# 14 --------------------------------------------------------------------------------------------------------
def test_14_cancel_penalty_on_rollback(api, scale):
    from datetime import datetime
    STATE.now = datetime(2027, 1, 10, 9, 0)  # inside the hotels' free-cancellation windows
    cid = make(api, "lcc", scale)
    arm("Air.Ticket", "sold_out")
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "rolled_back", r
    hotel = next(iter(STATE.hotel_bookings.values()))
    assert hotel["BookingStatus"] == "Cancelled" and hotel["CancellationCharge"] > 0
    lines = ledger(cid)
    assert [li.kind for li in lines] == ["penalty"]
    assert lines[0].payer_id == "agency" and lines[0].amount_paise == round(hotel["CancellationCharge"] * 100)


# 15 --------------------------------------------------------------------------------------------------------
def test_15_transfer_cancel_fails_during_rollback(api, scale):
    cid = make(api, "lcc", scale)
    arm("Air.Ticket", "sold_out")
    arm("Transfer.Cancel", "error")
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "failed", r
    assert sum("Could not undo" in x for x in r["needs_attention"]) == 1
    assert not live("hotel")  # the rest of the rollback still ran
    assert len(live("transfer")) == 1
