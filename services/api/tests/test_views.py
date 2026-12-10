"""The desk's read models (/views) and the demo controls (/demo) the guided demo drives."""

from __future__ import annotations

ZENITH = "trp_zenith_goa"


def _stage(api, trip_id):
    return next(t for t in api.get("/views/overview").json()["trips"] if t["trip_id"] == trip_id)


def test_overview_follows_a_trip_from_brief_to_disruption(api):
    ov = api.get("/views/overview").json()
    assert ov["kpis"]["trips"] == 2 and ov["kpis"]["travellers"] == 68
    assert _stage(api, ZENITH)["stage"] == "brief"

    api.post(f"/trips/{ZENITH}/copilot", json={"text": "Plan this from the brief"})
    card = _stage(api, ZENITH)
    assert card["stage"] == "quoted" and card["quote_total_paise"] > 0
    assert card["per_head_paise"] < card["budget_per_head_paise"] == 32_000 * 100

    plan = api.get(f"/views/trips/{ZENITH}/plan").json()
    origins = {g["origin"]: g for g in plan["groups"]}
    assert set(origins) == {"BOM", "BLR", "DEL"}
    assert origins["BOM"]["count"] == 12 and origins["BOM"]["outbound"]["pnrs"] == 2  # TBO seats 9 a PNR

    r = api.post(f"/trips/{ZENITH}/copilot", json={"text": "Book it"}).json()
    change_id = r["steps"][-1]["summary"].split()[2]
    ov = api.get("/views/overview").json()
    assert _stage(api, ZENITH)["stage"] == "approve"
    assert [a["change_id"] for a in ov["approvals"]] == [change_id]

    tok = api.post(f"/changes/{change_id}/approve", json={"approver": "farah"}).json()["token"]
    assert api.post(f"/changes/{change_id}/execute", json={"token": tok}).json()["status"] == "done"
    ov = api.get("/views/overview").json()
    assert _stage(api, ZENITH)["stage"] == "booked"
    assert ov["kpis"]["booked_paise"] > 0 and ov["kpis"]["watched_pnrs"] > 0
    assert any(a["action"].startswith("change.") for a in api.get(f"/views/activity?trip_id={ZENITH}").json())

    api.post("/demo/cancel-flight", json={"airline": "6E", "number": "2134", "date": "2027-01-14"})
    card = _stage(api, ZENITH)
    assert card["stage"] == "disrupted"
    assert card["disruptions"][0]["flight"].startswith("6E 2134")


def test_demo_controls_arm_failures_and_reset(api):
    assert api.post("/demo/fail-next", json={"endpoint": "Air.Ticket", "mode": "sold_out", "times": 1}).json()["ok"]
    assert len(api.get("/demo/state").json()["fail_switches"]) == 1

    api.post(f"/trips/{ZENITH}/copilot", json={"text": "Plan this from the brief"})
    assert _stage(api, ZENITH)["stage"] == "quoted"

    r = api.post("/demo/reset").json()
    assert r["ok"] and set(r["trips"]) == {ZENITH, "trp_udaipur_wedding"}
    assert api.get("/demo/state").json()["fail_switches"] == []
    assert _stage(api, ZENITH)["stage"] == "brief"
