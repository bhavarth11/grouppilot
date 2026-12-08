"""The disruption conversation: the 05:50 Delhi flight is cancelled after the Zenith trip is booked."""

from __future__ import annotations

import pytest

from grouppilot.core import models as m
from grouppilot.safewrite import execute as ex
from tbo_mock.air import airline_cancel
from tbo_mock.state import STATE

TRIP = "trp_zenith_goa"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(ex, "sleep", lambda _s: None)


def book_trip(api):
    api.post(f"/trips/{TRIP}/copilot", json={"text": "Plan this from the brief"})
    r = api.post(f"/trips/{TRIP}/copilot", json={"text": "Book it"}).json()
    cid = r["steps"][-1]["summary"].split()[2]
    tok = api.post(f"/changes/{cid}/approve", json={"approver": "agent"}).json()["token"]
    assert api.post(f"/changes/{cid}/execute", json={"token": tok}).json()["status"] == "done"


def cancel(airline, number, day="2027-01-14"):
    key = f"{airline}{number}@{day}"
    STATE.cancelled_flights.add(key)
    return airline_cancel(key)


def test_nothing_cancelled(api):
    book_trip(api)
    r = api.post(f"/trips/{TRIP}/copilot", json={"text": "Is any flight cancelled?"}).json()
    assert [s["tool"] for s in r["steps"]] == ["find_disruptions"]
    assert "no cancelled flights" in r["reply"]


def test_delhi_flight_cancelled(api, session):
    book_trip(api)
    assert cancel("6E", "2134")
    r = api.post(f"/trips/{TRIP}/copilot", json={"text": "The 05:50 Delhi flight is cancelled"}).json()
    assert [s["tool"] for s in r["steps"]] == ["find_disruptions", "propose_rebooking"]
    assert all(s["ok"] for s in r["steps"])
    reply = r["reply"]
    assert "6E 2134 DEL-GOI" in reply and "cancelled by the airline" in reply
    assert "Refunds:" in reply and "approve" in reply and "Hotel nights and transfers kept" in reply
    change = session.query(m.Change).filter_by(trip_id=TRIP, kind="disruption_rebook").one()
    assert change.status == "proposed"

    # The agent names another listed flight: the copilot proposes that one instead.
    first = r["reply"]
    other = first.split("Other options: ")[1].split(" at ")[0] if "Other options: " in first else None
    if other:
        r2 = api.post(f"/trips/{TRIP}/copilot", json={"text": f"Put them on {other} instead"}).json()
        assert [s["tool"] for s in r2["steps"]] == ["find_disruptions", "propose_rebooking", "propose_rebooking"]
        assert f"to {other}," in r2["reply"]


def test_stream_shows_the_rebooking(api):
    book_trip(api)
    cancel("6E", "2134")
    with api.stream("POST", f"/trips/{TRIP}/copilot/stream", json={"text": "6E 2134 got cancelled"}) as resp:
        body = "".join(resp.iter_text())
    assert "event: step" in body and "propose_rebooking" in body and "event: reply" in body
