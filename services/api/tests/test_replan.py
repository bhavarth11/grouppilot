"""Plans changed: a booked trip moves to new dates. Compare the options with TBO's cancellation charges, then
one approved change books the new trip first and cancels the old bookings last."""

from __future__ import annotations

ZENITH = "trp_zenith_goa"
ASK = "Zenith's CEO can't make the 14th. Can we push the offsite by a week? What does each option cost?"


def _book(api):
    api.post(f"/trips/{ZENITH}/copilot", json={"text": "Plan this from the brief"})
    r = api.post(f"/trips/{ZENITH}/copilot", json={"text": "Book it"}).json()
    change_id = r["steps"][-1]["summary"].split()[2]
    tok = api.post(f"/changes/{change_id}/approve", json={"approver": "farah"}).json()["token"]
    assert api.post(f"/changes/{change_id}/execute", json={"token": tok}).json()["status"] == "done"


def test_moving_a_booked_trip_compares_options_then_cancels_and_rebooks(api):
    _book(api)
    plan_before = api.get(f"/views/trips/{ZENITH}/plan").json()

    r = api.post(f"/trips/{ZENITH}/copilot", json={"text": ASK}).json()
    assert r["steps"][-1]["tool"] == "compare_trip_moves" and r["steps"][-1]["ok"]
    assert "Option 1:" in r["reply"] and "Option 3:" in r["reply"]
    assert "cancellation charges" in r["reply"]
    # Comparing books and cancels nothing, and the trip page still shows the booked plan.
    def booked(plan):
        return {k: v for k, v in plan.items() if k != "considered"}  # searches add options considered, not bookings

    assert booked(api.get(f"/views/trips/{ZENITH}/plan").json()) == booked(plan_before)

    r = api.post(f"/trips/{ZENITH}/copilot", json={"text": "Go with option 2"}).json()
    assert r["steps"][-1]["tool"] == "propose_trip_move", r["reply"]
    change_id = r["steps"][-1]["summary"].split()[1].rstrip(":")
    pv = api.get(f"/changes/{change_id}").json()
    assert pv["can_approve"], [c for c in pv["checks"] + pv["policy"] if not c["ok"]]
    ops = [o["op"] for o in pv["diff"]["ops"]]
    first_cancel = min(i for i, o in enumerate(ops) if o in ("air.change_request", "hotel.cancel", "transfer.cancel"))
    assert max(i for i, o in enumerate(ops) if o == "air.ticket") < first_cancel  # new trip booked before old let go
    kinds = {x["kind"] for x in pv["diff"]["money"]}
    assert {"refund", "charge"} <= kinds

    tok = api.post(f"/changes/{change_id}/approve", json={"approver": "farah"}).json()["token"]
    out = api.post(f"/changes/{change_id}/execute", json={"token": tok}).json()
    assert out["status"] == "done", out

    trip = api.get(f"/trips/{ZENITH}").json()
    data = trip.get("data", trip)
    assert data["start_date"] == "2027-01-21" and data["end_date"] == "2027-01-23"
    assert data["must_arrive_by"].startswith("2027-01-21")
    plan = api.get(f"/views/trips/{ZENITH}/plan").json()
    assert booked(plan) != booked(plan_before)


def _move(api, option: int) -> str:
    api.post(f"/trips/{ZENITH}/copilot", json={"text": ASK})
    r = api.post(f"/trips/{ZENITH}/copilot", json={"text": f"Go with option {option}"}).json()
    return r["steps"][-1]["summary"].split()[1].rstrip(":")


def _run(api, change_id: str) -> dict:
    tok = api.post(f"/changes/{change_id}/approve", json={"approver": "farah"}).json()["token"]
    return api.post(f"/changes/{change_id}/execute", json={"token": tok}).json()



def test_options_never_offer_a_hotel_without_a_venue(api):
    _book(api)
    api.post(f"/trips/{ZENITH}/copilot", json={"text": ASK})
    opts = api.get(f"/views/trips/{ZENITH}/moves").json()["options"]
    assert [o["n"] for o in opts] == [1, 2, 3]
    assert "no conference hall" not in (opts[1]["hotel_notes"] or "").lower()
    for o in opts:  # the arithmetic on the card adds up, in whole rupees
        assert o["extra_paise"] == o["price_diff_paise"] + o["cancellation_paise"]
        assert o["extra_paise"] % 100 == o["per_head_after_paise"] % 100 == 0


def test_if_the_new_trip_cannot_be_booked_nothing_old_is_cancelled(api):
    _book(api)
    change_id = _move(api, 2)
    api.post("/demo/fail-next", json={"endpoint": "Air.Ticket", "mode": "sold_out", "times": 1})
    out = _run(api, change_id)
    assert out["status"] == "rolled_back", out
    assert {s["status"] for s in out["steps"] if s["op"] in ("air.change_request", "hotel.cancel", "transfer.cancel")} \
        == {"pending"}
    trip = api.get(f"/trips/{ZENITH}").json()
    assert trip.get("data", trip)["start_date"] == "2027-01-14"


def test_if_tbo_refuses_to_cancel_an_old_booking_the_new_trip_stays_and_the_agent_is_told(api):
    _book(api)
    change_id = _move(api, 2)
    api.post("/demo/fail-next", json={"endpoint": "Hotel.Cancel", "mode": "error", "times": 9})
    out = _run(api, change_id)
    assert out["status"] == "done", out
    assert len(out["needs_attention"]) == 1 and "by hand" in out["needs_attention"][0]
    assert not [s for s in out["steps"] if s["status"] == "compensated"]
    trip = api.get(f"/trips/{ZENITH}").json()
    assert trip.get("data", trip)["start_date"] == "2027-01-21"


def test_a_cancel_that_times_out_is_checked_before_retrying(api):
    _book(api)
    change_id = _move(api, 2)
    api.post("/demo/fail-next", json={"endpoint": "Hotel.Cancel", "mode": "timeout_after_commit", "times": 1})
    out = _run(api, change_id)
    assert out["status"] == "done" and not out["needs_attention"], out
    step = next(s for s in out["steps"] if s["op"] == "hotel.cancel")
    assert step["result"].get("reconciled")
