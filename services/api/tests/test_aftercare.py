"""Everyday changes to a booked trip: drop-outs, a full cancellation and a wrong name, each as one approved change."""

from __future__ import annotations

from test_replan import ASK, ZENITH, _book, _run

from tbo_mock.state import STATE


def _say(api, text: str) -> dict:
    return api.post(f"/trips/{ZENITH}/copilot", json={"text": text}).json()


def _change(r: dict) -> str:
    return r["steps"][-1]["summary"].split()[1].rstrip(":")


def _diff(api, r: dict) -> dict:
    pv = api.get(f"/changes/{_change(r)}").json()
    assert pv["can_approve"], [c for c in pv["checks"] + pv["policy"] if not c["ok"]]
    return pv["diff"]


def _tbo() -> dict:
    return {"hotel": list(STATE.hotel_bookings.values()), "transfer": list(STATE.transfer_bookings.values()),
            "change_requests": list(STATE.change_requests.values())}


def _drop(api, names: str, gone: int, rooms: int) -> dict:
    """Run a drop-out end to end and check the money and TBO's side of it. Returns the approved diff."""
    r = _say(api, f"{names} have dropped out. What do we get back?")
    assert r["steps"][-1]["tool"] == "propose_drop_travellers", r["reply"]
    d = _diff(api, r)
    reqs = [o for o in d["ops"] if o["op"] == "air.change_request"]
    assert all(o["params"]["request_type"] == 2 for o in reqs)
    assert sum(len(o["params"]["ticket_ids"]) for o in reqs) == gone * 2
    assert sum(o["expected_paise"] for o in reqs) == gone * 2 * 3500 * 100
    before = api.get(f"/views/trips/{ZENITH}/plan").json()["quote"]["total_paise"]
    out = _run(api, d["change_id"])
    assert out["status"] == "done" and not out["needs_attention"], out
    plan = api.get(f"/views/trips/{ZENITH}/plan").json()
    assert plan["trip"]["travellers"] == 28 - gone
    # What comes back is the old bill less the new bill less the airline's charges.
    assert (before - plan["quote"]["total_paise"] - gone * 2 * 3500 * 100
            == d["total_refund_paise"] - d["total_charge_paise"])
    live = [b for b in _tbo()["hotel"] if b["BookingStatus"] == "Confirmed"]
    assert len(live) == 1 and live[0]["NoOfRooms"] == rooms
    return d


def test_two_people_drop_out_and_the_trip_can_still_move(api):
    _book(api)
    d = _drop(api, "Pooja Shetty and Nikhil Patil", 2, 14)  # 13 more rooms aren't on sale while we hold 14
    assert "hotel.cancel" not in [o["op"] for o in d["ops"]] and "14 rooms kept" in " ".join(d["after"])
    # Nobody still travelling pays more: only Zenith's bill moves, by their fares less the airline's charges.
    assert {x["payer_id"] for x in d["money"]} == {"zg_pay_company"} and d["total_charge_paise"] == 4 * 3500 * 100
    # The 26 who are left can still be moved, and nobody's ticket is cancelled twice.
    r = _say(api, ASK)
    assert r["steps"][-1]["ok"], r["reply"]
    assert api.get(f"/views/trips/{ZENITH}/moves").json()["travellers"] == 26
    out = _run(api, _change(_say(api, "Go with option 1")))
    assert out["status"] == "done" and not out["needs_attention"], out


def test_a_whole_city_drops_out_and_fewer_rooms_are_booked_before_the_old_ones_go(api):
    _book(api)
    names = ("Priya Nair, Amit Deshpande, Sneha Joshi, Vikram Rao, Ananya Iyer, Karan Mehta, Pooja Shetty, "
             "Nikhil Patil, Meera Pillai and Arjun Sawant")
    d = _drop(api, names, 10, 9)
    ops = [o["op"] for o in d["ops"]]
    assert ops.index("hotel.book") < ops.index("air.change_request") < ops.index("hotel.cancel")


def test_cancelling_the_whole_trip_refunds_payers_less_the_charges(api):
    _book(api)
    r = _say(api, "Zenith wants to cancel the whole offsite. What do we get back?")
    assert r["steps"][-1]["tool"] == "propose_calling_off_trip", r["reply"]
    d = _diff(api, r)
    paid = api.get(f"/views/trips/{ZENITH}/plan").json()["quote"]["total_paise"]
    assert d["total_refund_paise"] == paid and d["total_charge_paise"] == 28 * 2 * 3500 * 100
    out = _run(api, d["change_id"])
    assert out["status"] == "done" and not out["needs_attention"], out
    tbo = _tbo()
    assert {b["BookingStatus"] for b in tbo["hotel"] + tbo["transfer"]} == {"Cancelled"}
    assert len(tbo["change_requests"]) == 56
    card = api.get(f"/views/trips/{ZENITH}/plan").json()["trip"]
    assert card["stage"] == "cancelled"


def test_a_wrong_name_goes_to_the_airline_as_a_reissue(api):
    _book(api)
    r = _say(api, "Rajat Verma's ID says Rajat Varma. Can you fix the name?")
    assert r["steps"][-1]["tool"] == "propose_name_correction", r["reply"]
    d = _diff(api, r)
    assert d["total_charge_paise"] == 0
    out = _run(api, d["change_id"])
    assert out["status"] == "done", out
    crs = _tbo()["change_requests"]
    assert len(crs) == 2 and {c["RequestType"] for c in crs} == {3}
    trip = api.get(f"/trips/{ZENITH}").json()
    assert "Rajat Varma" in [t["name"] for t in trip["traveller_list"]]


def test_these_need_a_booked_trip_and_a_name(api):
    r = _say(api, "Zenith has cancelled the whole offsite")
    assert not any(s["tool"] == "propose_calling_off_trip" for s in r["steps"])
    _book(api)
    assert "full names" in _say(api, "Two people dropped out")["reply"]
    # A flight the airline cancelled is a disruption, not the client calling off the trip.
    r = _say(api, "IndiGo cancelled 6E 2134 on this trip. What do we do?")
    assert not any(s["tool"] == "propose_calling_off_trip" for s in r["steps"])


def test_moving_after_a_name_request_is_open_does_not_hide_the_ticket_tbo_wont_cancel(api):
    _book(api)
    _run(api, _change(_say(api, "Rajat Verma's ID says Rajat Varma. Can you fix the name?")))
    _say(api, ASK)
    out = _run(api, _change(_say(api, "Go with option 1")))
    assert out["status"] == "done"
    assert len(out["needs_attention"]) == 2  # his two PNRs have an open request: the agent finishes them by hand
