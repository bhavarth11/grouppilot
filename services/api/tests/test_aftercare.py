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
    assert "hotel.cancel" not in [o["op"] for o in d["ops"]] and any(
        x == "14 rooms kept, because the hotel doesn't have 13 other rooms free to swap to" for x in d["after"]), d["after"]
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
    # Time left, not a date: the demo's own date would contradict it.
    checks = {c["name"]: c["detail"] for c in api.get(f"/changes/{d['change_id']}").json()["checks"]}
    assert checks["not_expired"] == "Proposal valid for 120 more minutes"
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


def _experiences() -> list[dict]:
    return [b for b in STATE.experience_bookings.values() if b["BookingStatus"] == "Confirmed"]


def test_an_experience_is_added_for_the_whole_group_and_nothing_else_changes(api):
    _book(api)
    r = _say(api, "Any experiences for the whole group on the first evening?")
    assert r["steps"][-1]["tool"] == "search_experiences" and "Sunset cruise" in r["reply"], r["reply"]
    assert "Spice farm" not in r["reply"]  # starts before everyone has landed
    before = api.get(f"/views/trips/{ZENITH}/plan").json()["quote"]
    r = _say(api, "Add the sunset cruise")
    assert r["steps"][-1]["tool"] == "propose_experience" and r["steps"][-1]["ok"], r["reply"]
    d = _diff(api, r)
    assert [o["op"] for o in d["ops"]] == ["experience.book", "trip.update", "ledger.post", "notify"]
    assert not _experiences()  # nothing is booked before approval
    out = _run(api, d["change_id"])
    assert out["status"] == "done" and not out["needs_attention"], out
    assert [b["PaxCount"] for b in _experiences()] == [28]
    plan = api.get(f"/views/trips/{ZENITH}/plan").json()
    assert plan["quote"]["total_paise"] - before["total_paise"] == d["total_charge_paise"]
    assert sum(p["amount_paise"] for p in plan["quote"]["by_payer"]) == plan["quote"]["total_paise"]
    assert [e["name"] for e in plan["experiences"]] == ["Sunset cruise on the Mandovi"]
    assert len(plan["groups"]) == 3 and plan["hotels"] and plan["transfers"]


def test_a_booked_experience_moves_with_the_trip_and_is_refunded_on_cancellation(api):
    _book(api)
    _run(api, _change(_say(api, "Add the sunset cruise")))
    r = _say(api, ASK)
    assert r["steps"][-1]["ok"], r["reply"]
    opts = api.get(f"/views/trips/{ZENITH}/moves").json()["options"]
    n = next(o["n"] for o in opts if any(e["included"] for e in o["things_to_do"]))
    out = _run(api, _change(_say(api, f"Go with option {n}")))
    assert out["status"] == "done" and not out["needs_attention"], out
    start = api.get(f"/views/trips/{ZENITH}/plan").json()["trip"]["start_date"]
    assert [b["ExperienceDate"] for b in _experiences()] == [start]  # the old one is cancelled
    out = _run(api, _change(_say(api, "Zenith wants to cancel the whole offsite. What do we get back?")))
    assert out["status"] == "done" and not out["needs_attention"], out
    assert not _experiences()


def test_an_experience_can_be_added_while_choosing_a_new_date(api):
    _book(api)
    _say(api, ASK)
    opts = api.get(f"/views/trips/{ZENITH}/moves").json()["options"]
    o = next(o for o in opts if any("dinner" in e["name"].lower() for e in o["things_to_do"]))
    dinner = next(e for e in o["things_to_do"] if "dinner" in e["name"].lower())
    r = _say(api, f"Go with option {o['n']} and add the group dinner")
    assert "dinner added" in r["reply"], r["reply"]
    assert "spice" in _say(api, f"Go with option {o['n']} and add the spice farm")["reply"]  # not offered on day one
    r = _say(api, f"Go with option {o['n']} and add the group dinner")
    out = _run(api, _change(r))
    assert out["status"] == "done" and not out["needs_attention"], out
    plan = api.get(f"/views/trips/{ZENITH}/plan").json()
    assert plan["experiences"][0]["amount_paise"] == plan["quote"]["total_paise"] - o["total_paise"]
    assert abs(plan["experiences"][0]["amount_paise"] - dinner["per_head_paise"] * 28) < 28 * 100


def test_a_full_experience_books_nothing(api):
    _book(api)
    d = _diff(api, _say(api, "Add the sunset cruise"))
    before = api.get(f"/views/trips/{ZENITH}/plan").json()["quote"]
    # Another group takes the places between the proposal and the approval.
    STATE.experience_bookings["EXB1"] = {"BookingId": "EXB1", "ClientReferenceId": "another-group",
                                         "ExperienceCode": "GOI-CRUISE", "ExperienceDate": "2027-01-14",
                                         "PaxCount": 60, "BookingStatus": "Confirmed"}
    out = _run(api, d["change_id"])
    assert out["status"] != "done", out
    after = api.get(f"/views/trips/{ZENITH}/plan").json()
    assert after["quote"]["id"] == before["id"] and not after["experiences"]


JOINERS = "Isha Kapoor and Dev Malhotra are joining late from Mumbai. What will it cost?"


def test_two_people_join_late_and_nobody_elses_bill_changes(api):
    _book(api)
    before = api.get(f"/views/trips/{ZENITH}/plan").json()
    links = len(api.get(f"/trips/{ZENITH}/guest-links").json())
    r = _say(api, JOINERS)
    assert r["steps"][-1]["tool"] == "propose_join_travellers" and r["steps"][-1]["ok"], r["reply"]
    d = _diff(api, r)
    # Until it is approved, the trip is exactly as it was.
    trip = api.get(f"/trips/{ZENITH}").json()
    assert trip["travellers"] == 28 and "Isha Kapoor" not in [t["name"] for t in trip["traveller_list"]]
    assert len(api.get(f"/trips/{ZENITH}/guest-links").json()) == links
    ops = [o["op"] for o in d["ops"]]
    assert ops.count("air.ticket") == 2 and ops.index("hotel.book") < ops.index("air.ticket")
    out = _run(api, d["change_id"])
    assert out["status"] == "done" and not out["needs_attention"], out
    after = api.get(f"/views/trips/{ZENITH}/plan").json()
    assert after["trip"]["travellers"] == 30
    assert after["quote"]["total_paise"] - before["quote"]["total_paise"] == d["total_charge_paise"]
    was = {p["payer_id"]: p["amount_paise"] for p in before["quote"]["by_payer"]}
    now = {p["payer_id"]: p["amount_paise"] for p in after["quote"]["by_payer"]}
    assert {p for p in now if now[p] != was.get(p)} == {"zg_pay_company"}
    mumbai = next(g for g in after["groups"] if g["origin"] == "BOM")
    assert mumbai["count"] == 14 and mumbai["outbound"]["pax"] == 14 and mumbai["return"]["pax"] == 14
    assert [h["rooms"] for h in after["hotels"]] == [15]  # one card for the group and the joiners
    live = [b for b in _tbo()["hotel"] if b["BookingStatus"] == "Confirmed"]
    assert sorted(b["NoOfRooms"] for b in live) == [1, 14]
    # The bigger group can still move, and then cancel, with nothing left behind.
    assert _say(api, ASK)["steps"][-1]["ok"]
    out = _run(api, _change(_say(api, "Go with option 1")))
    assert out["status"] == "done" and not out["needs_attention"], out
    assert api.get(f"/views/trips/{ZENITH}/plan").json()["trip"]["travellers"] == 30
    out = _run(api, _change(_say(api, "Zenith wants to cancel the whole offsite. What do we get back?")))
    assert out["status"] == "done" and not out["needs_attention"], out
    assert not [b for b in _tbo()["hotel"] + _tbo()["transfer"] if b["BookingStatus"] == "Confirmed"]


def test_joiners_take_a_room_left_empty_by_drop_outs(api):
    _book(api)
    _drop(api, "Pooja Shetty and Nikhil Patil", 2, 14)
    r = _say(api, JOINERS)
    assert r["steps"][-1]["ok"] and "already paid for" in r["reply"], r["reply"]
    d = _diff(api, r)
    assert "hotel.book" not in [o["op"] for o in d["ops"]]
    out = _run(api, d["change_id"])
    assert out["status"] == "done" and not out["needs_attention"], out
    assert api.get(f"/views/trips/{ZENITH}/plan").json()["trip"]["travellers"] == 28


def test_a_refused_ticket_leaves_the_trip_without_the_joiners(api):
    _book(api)
    d = _diff(api, _say(api, JOINERS))
    before = api.get(f"/views/trips/{ZENITH}/plan").json()
    api.post("/demo/fail-next", json={"endpoint": "Air.Ticket", "mode": "sold_out", "times": 1})
    out = _run(api, d["change_id"])
    assert out["status"] == "rolled_back", out
    after = api.get(f"/views/trips/{ZENITH}/plan").json()
    assert after["trip"]["travellers"] == 28 and after["quote"]["id"] == before["quote"]["id"]
    assert [b["NoOfRooms"] for b in _tbo()["hotel"] if b["BookingStatus"] == "Confirmed"] == [14]
