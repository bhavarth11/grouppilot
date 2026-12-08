"""Refine turns: find_travellers and revise_quote, through the tool registry and the scripted copilot."""

from __future__ import annotations

from grouppilot.copilot import checks, service
from grouppilot.core import models as m
from grouppilot.tools import registry

TRIP = "trp_zenith_goa"


def ctx(session):
    return registry.ToolContext(session=session, actor="copilot", trip_id=TRIP)


def plan(session, trip=TRIP):
    return service.chat(session, trip, "Plan this from the brief")


def draft(session, trip=TRIP):
    return (session.query(m.Quote).filter_by(trip_id=trip, status="draft")
            .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())


def test_scripted_plans_pass_the_checks(session):
    for trip in ("trp_zenith_goa", "trp_udaipur_wedding"):
        plan(session, trip)
        assert checks.plan_failures(session, trip) == [], trip


def test_find_travellers(session):
    r = registry.call(ctx(session), "find_travellers", {"trip_id": TRIP, "query": "priya"})
    assert r.ok and r.data["count"] == 1
    t = r.data["travellers"][0]
    assert t["name"] == "Priya Nair" and t["household_payer"] == "Priya Nair" and t["id"].startswith("zg_t")
    r = registry.call(ctx(session), "find_travellers", {"trip_id": TRIP, "origin": "del"})
    assert r.data["count"] == 7
    r = registry.call(ctx(session), "find_travellers", {"trip_id": "trp_udaipur_wedding", "query": "ground-floor"})
    assert {t["name"] for t in r.data["travellers"]} == {"Om Prakash Sharma", "Shanti Sharma"}


def test_revise_needs_a_draft(session):
    r = registry.call(ctx(session), "revise_quote", {"trip_id": TRIP, "remove_option_ids": ["F1"]})
    assert not r.ok and "no draft quote" in r.summary


def test_move_group_to_another_flight(session):
    plan(session)
    before = draft(session).data
    out = service.chat(session, TRIP, "Move the Delhi group to the Air India flight")
    after = draft(session).data
    assert after["id"] != before["id"]
    del_flights = {ln["description"].split(" DEL")[0] for ln in after["lines"]
                   if ln["product"] == "air" and "DEL-GOI" in ln["description"]}
    assert del_flights == {"AI 883"}
    assert after["total_paise"] > before["total_paise"]
    assert "AI 883" in out["reply"] and "can be held" in out["reply"]
    assert [s["tool"] for s in out["steps"]] == ["get_trip", "search_flights", "revise_quote"]
    assert checks.plan_failures(session, TRIP, refine=True) == []
    # Everyone else is untouched: same option ids, same travellers.
    def rest(q):
        return sorted((ln["option_id"], tuple(ln["travellers"])) for ln in q["lines"] if "DEL-GOI" not in ln["description"])
    assert rest(before) == rest(after)


def test_single_room_top_up(session):
    plan(session)
    out = service.chat(session, TRIP, "Add a single-room top-up for Priya")
    q = draft(session).data
    priya = "zg_t03"
    hotel = [ln for ln in q["lines"] if ln["product"] == "hotel" and priya in ln["travellers"]]
    assert len(hotel) == 1 and hotel[0]["is_topup"] and hotel[0]["payer_id"] == "zg_pay_h02"
    assert hotel[0]["travellers"] == [priya]
    assert "Priya Nair" in out["reply"] and "top-up" in out["reply"]
    assert checks.plan_failures(session, TRIP, refine=True) == []


def test_revise_quote_add_and_remove(session):
    plan(session)
    q = draft(session).data
    transfer = next(ln["option_id"] for ln in q["lines"] if ln["product"] == "transfer")
    r = registry.call(ctx(session), "revise_quote", {"trip_id": TRIP, "remove_option_ids": [transfer]})
    assert r.ok and r.data["total_change_inr"] < 0 and r.data["previous_quote_id"] == q["id"]
    assert all(ln["option_id"] != transfer for ln in draft(session).data["lines"])
    r = registry.call(ctx(session), "revise_quote", {"trip_id": TRIP, "add": [{"option_id": transfer,
                                                                             "travellers": "origin:BOM"}]})
    assert r.ok and r.data["total_change_inr"] > 0
    r = registry.call(ctx(session), "revise_quote", {"trip_id": TRIP, "move": [
        {"from_option_id": "F999", "to_option_id": "F1"}]})
    assert not r.ok and "isn't in the draft quote" in r.summary
