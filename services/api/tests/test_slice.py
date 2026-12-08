"""The core, end to end over HTTP: chat to a priced multi-product quote, propose, preview, approve, execute."""

from __future__ import annotations

TRIP = "trp_zenith_goa"


def test_chat_to_quote_to_approval(api):
    assert api.get("/health").json()["copilot"] == "scripted"
    trips = api.get("/trips").json()
    assert {t["trip_id"] for t in trips} == {"trp_zenith_goa", "trp_udaipur_wedding"}

    r = api.post(f"/trips/{TRIP}/copilot", json={"text": "Plan this from the brief"}).json()
    assert "Quote ready" in r["reply"]
    quote = api.get(f"/trips/{TRIP}/quote").json()
    assert {ln["product"] for ln in quote["lines"]} == {"air", "hotel", "transfer"}

    r = api.post(f"/trips/{TRIP}/copilot", json={"text": "Looks good, book it"}).json()
    assert r["steps"][-1]["tool"] == "propose_booking"
    change_id = r["steps"][-1]["summary"].split()[2]

    pv = api.get(f"/changes/{change_id}").json()
    assert pv["can_approve"], pv
    assert pv["diff"]["total_charge_paise"] == quote["total_paise"]
    ops = [o["op"] for o in pv["diff"]["ops"]]
    tickets = [i for i, o in enumerate(ops) if o == "air.ticket"]
    reversible = [i for i, o in enumerate(ops) if o in ("hotel.prebook", "air.hold", "transfer.book", "group_desk.request")]
    assert max(reversible) < min(tickets)  # pay-now steps run last

    tok = api.post(f"/changes/{change_id}/approve", json={"approver": "anjali"}).json()
    assert tok["token"].startswith("v1.")
    assert api.post(f"/changes/{change_id}/approve", json={}).status_code == 409  # already approved
    assert api.post(f"/changes/{change_id}/execute", json={"token": "v1.bad.sig"}).status_code == 409
    r = api.post(f"/changes/{change_id}/execute", json={"token": tok["token"]})
    assert r.status_code == 200 and r.json()["status"] == "done", r.json()
    again = api.post(f"/changes/{change_id}/execute", json={"token": tok["token"]}).json()
    assert again["status"] == "done" and again["repeat"] is True  # a double click reports, never re-books
    assert api.get(f"/trips/{TRIP}").json()["version"] > pv["diff"]["base_version"]

    chat = api.get(f"/trips/{TRIP}/copilot").json()
    assert len(chat["messages"]) == 4
    audit = api.get("/ops/audit", params={"trip_id": TRIP}).json()
    assert {"change.proposed", "change.approved", "change.token_rejected", "change.done"} <= {a["action"] for a in audit}


def test_kill_switch_blocks_approval(api):
    api.post(f"/trips/{TRIP}/copilot", json={"text": "plan"})
    r = api.post(f"/trips/{TRIP}/copilot", json={"text": "book it"}).json()
    change_id = r["steps"][-1]["summary"].split()[2]
    api.post("/ops/kill-switch", json={"enabled": True})
    assert api.get(f"/changes/{change_id}").json()["can_approve"] is False
    assert api.post(f"/changes/{change_id}/approve", json={}).status_code == 409


def test_tools_listed(api):
    names = {t["name"] for t in api.get("/tools").json()}
    assert {"get_trip", "search_flights", "search_hotels", "search_transfers", "build_quote", "get_quote",
            "propose_booking"} <= names
