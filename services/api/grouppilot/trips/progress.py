"""The execution progress view: each op of an approved change with the status of its execution step.

Reads only. The safe write layer (builder 1) writes ExecutionStep rows as it runs; the trip page polls this while
a change executes, so the agent watches holds, bookings and tickets land one by one, or the rollback.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..core import models as m

FINISHED = {"done", "rolled_back", "failed", "voided", "rejected", "expired"}


def progress(s: Session, trip_id: str, change_id: str) -> dict[str, Any]:
    row = s.get(m.Change, change_id)
    if row is None or row.trip_id != trip_id:
        raise LookupError(f"No change {change_id} on trip {trip_id}")
    ops = row.diff.get("ops", [])
    steps = {x.seq: x for x in s.query(m.ExecutionStep).filter_by(change_id=change_id)}
    out = []
    for op in sorted(ops, key=lambda o: o["seq"]):
        st = steps.get(op["seq"])
        out.append({"seq": op["seq"], "op": op["op"], "label": op.get("params", {}).get("label") or op["op"],
                    "reversible": op.get("reversible", True), "status": st.status if st else "pending",
                    "attempts": st.attempts if st else 0, "result": st.result if st else {}})
    counts: dict[str, int] = {}
    for x in out:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    ledger = [{"payer_id": li.payer_id, "kind": li.kind, "amount_paise": li.amount_paise,
               "description": li.description}
              for li in s.query(m.LineItem).filter_by(change_id=change_id).order_by(m.LineItem.id)]
    return {"change_id": change_id, "status": row.status, "finished": row.status in FINISHED,
            "kind": row.kind, "summary": row.diff.get("summary"), "total_charge_paise": row.total_charge_paise,
            "total_refund_paise": row.diff.get("total_refund_paise", 0),
            "steps": out, "counts": counts, "ledger": ledger}


def changes(s: Session, trip_id: str) -> list[dict[str, Any]]:
    return [{"change_id": c.id, "status": c.status, "kind": c.kind, "summary": c.diff.get("summary"),
             "total_charge_paise": c.total_charge_paise, "proposed_by": c.proposed_by}
            for c in s.query(m.Change).filter_by(trip_id=trip_id).order_by(m.Change.created_at.desc(), m.Change.id)]
