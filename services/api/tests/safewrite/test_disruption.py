"""Disruption cascade: the airline cancels a booked flight; GroupPilot finds it, proposes one rebooking with
refunds per payer, and that change executes like any other."""

from __future__ import annotations

import pytest

from grouppilot.core import db
from grouppilot.core import models as m
from grouppilot.tools import registry
from tbo_mock.state import STATE

from .helpers import FSC_MINI, LCC_MINI, TRIP, approve, build_change, no_sleep, run


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    no_sleep(monkeypatch)


def tool(name: str, **args):
    with db.session_scope() as s:
        r = registry.call(registry.ToolContext(session=s, actor="agent", trip_id=TRIP), name, {"trip_id": TRIP, **args})
        return r


def book(api, spec) -> str:
    cid = build_change(**spec)
    assert run(api, cid, approve(api, cid)).json()["status"] == "done"
    return cid



def _sim_cancel(airline: str, number: str, day: str = "2027-01-14"):
    from tbo_mock.air import airline_cancel
    key = f"{airline}{number}@{day}"
    STATE.cancelled_flights.add(key)
    return airline_cancel(key)


def test_nothing_cancelled(api):
    book(api, LCC_MINI)
    r = tool("find_disruptions")
    assert r.ok and r.data["count"] == 0
    r = tool("propose_rebooking")
    assert not r.ok and "No flight" in r.data["error"]


def test_lcc_flight_cancelled_rebook_end_to_end(api):
    book(api, LCC_MINI)
    assert len(_sim_cancel("6E", "5317")) == 2
    found = tool("find_disruptions").data
    assert found["count"] == 2 and sum(len(a["travellers"]) for a in found["affected"]) == 12

    r = tool("propose_rebooking")
    assert r.ok, r.data
    d = r.data
    assert d["flights"][0]["cancelled"] == "6E 5317" and d["flights"][0]["options"]
    assert d["total_refund_inr"] > 0 and d["total_charge_inr"] > 0
    assert any("Hotel nights and transfers kept" in a for a in d["after"])
    steps = " ".join(d["steps"])
    assert steps.count("refund PNR") == 2 and "Ticket" in steps

    cid = d["change_id"]
    pv = api.get(f"/changes/{cid}").json()
    assert pv["can_approve"], pv
    out = run(api, cid, approve(api, cid)).json()
    assert out["status"] == "done", out
    assert len(STATE.change_requests) == 12  # one per ticket, as TBO does it
    new = [b for b in STATE.bookings.values() if b["Status"] == "Ticketed" and not b["AirlineCancelled"]]
    assert sum(len(b["Passengers"]) for b in new) == 12
    with db.session_scope() as s:
        old = s.query(m.Booking).filter_by(trip_id=TRIP, product="air", status="pending_airline").count()
        kinds = [li.kind for li in s.query(m.LineItem).filter_by(change_id=cid)]
    assert old == 2 and kinds.count("refund") == 12 and kinds.count("charge") == 12

    # the cancelled flight's refunds complete at the airline later
    STATE.advance(31)
    assert tool("find_disruptions").data["count"] == 0  # pending_airline bookings are no longer live


def test_fsc_cancelled_rebooks_with_holds_and_choose(api):
    book(api, FSC_MINI)
    _sim_cancel("AI", "663")
    first = tool("propose_rebooking").data
    options = first["flights"][0]["options"]
    assert len(options) >= 2
    other = options[-1]["option_id"]
    second = tool("propose_rebooking", choose={first["flights"][0]["cancelled_option_id"]: other}).data
    assert second["flights"][0]["picked"] == other
    out = run(api, second["change_id"], approve(api, second["change_id"])).json()
    assert out["status"] == "done", out


def test_change_request_timeout_is_not_sent_twice(api):
    book(api, LCC_MINI)
    _sim_cancel("6E", "5317")
    cid = tool("propose_rebooking").data["change_id"]
    from tbo_mock.state import FailSwitch
    STATE.fail_switches.append(FailSwitch("Air.SendChangeRequest", "timeout_after_commit"))
    out = run(api, cid, approve(api, cid)).json()
    assert out["status"] == "done", out
    assert len(STATE.change_requests) == 12
