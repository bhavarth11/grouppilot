"""The execution progress view reads the change's ops and the safe write layer's step rows."""

from __future__ import annotations

from grouppilot.core import models as m
from grouppilot.safewrite.execute import idempotency_key

TRIP = "trp_zenith_goa"


def propose(api):
    api.post(f"/trips/{TRIP}/copilot", json={"text": "Plan this from the brief"})
    api.post(f"/trips/{TRIP}/copilot", json={"text": "Book it"})
    rows = api.get(f"/trips/{TRIP}/changes").json()
    assert len(rows) == 1 and rows[0]["status"] == "proposed"
    return rows[0]["change_id"]


def test_progress_before_execution(api):
    cid = propose(api)
    p = api.get(f"/trips/{TRIP}/changes/{cid}/progress").json()
    assert p["status"] == "proposed" and not p["finished"]
    assert p["steps"] and all(x["status"] == "pending" for x in p["steps"])
    assert [x["seq"] for x in p["steps"]] == sorted(x["seq"] for x in p["steps"])
    assert any(not x["reversible"] for x in p["steps"]) and p["ledger"] == []


def test_progress_follows_step_rows(api, session):
    cid = propose(api)
    p = api.get(f"/trips/{TRIP}/changes/{cid}/progress").json()
    first, second = p["steps"][0], p["steps"][1]
    session.add(m.ExecutionStep(change_id=cid, seq=first["seq"], op=first["op"], status="done", attempts=1,
                                idempotency_key=idempotency_key(cid, first["seq"], first["op"]),
                                result={"ok": True}))
    session.add(m.ExecutionStep(change_id=cid, seq=second["seq"], op=second["op"], status="running",
                                idempotency_key=idempotency_key(cid, second["seq"], second["op"])))
    session.get(m.Change, cid).status = "executing"
    session.commit()
    p = api.get(f"/trips/{TRIP}/changes/{cid}/progress").json()
    assert p["status"] == "executing" and not p["finished"]
    assert [x["status"] for x in p["steps"][:3]] == ["done", "running", "pending"]
    assert p["counts"]["done"] == 1 and p["counts"]["running"] == 1


def test_unknown_change(api):
    assert api.get(f"/trips/{TRIP}/changes/chg_nope/progress").status_code == 404
    assert api.get("/trips/trp_udaipur_wedding/changes").json() == []
