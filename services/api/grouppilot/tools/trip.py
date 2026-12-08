"""Trip lookups."""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from ..contracts.tools import GetTripIn
from ..core import models as m
from .registry import ToolContext, ToolResult, tool


def trip_snapshot(s: Session, trip_id: str) -> dict[str, Any]:
    trip = s.get(m.Trip, trip_id)
    if trip is None:
        raise ValueError(f"No trip {trip_id}")
    travellers = s.query(m.Traveller).filter_by(trip_id=trip_id, status="active").all()
    households = s.query(m.Household).filter_by(trip_id=trip_id).all()
    payers = s.query(m.Payer).filter_by(trip_id=trip_id).all()
    quotes = s.query(m.Quote).filter_by(trip_id=trip_id).order_by(m.Quote.created_at.desc()).all()
    changes = s.query(m.Change).filter(m.Change.trip_id == trip_id,
                                       m.Change.status.in_(["proposed", "approved", "executing"])).all()
    by_origin = Counter(t.origin for t in travellers)
    pax_types = Counter(t.data.get("pax_type", "adult") for t in travellers)
    d = trip.data
    return {
        "trip_id": trip.id,
        "name": d["name"],
        "kind": d["kind"],
        "status": trip.status,
        "version": trip.version,
        "destination": d["destination"],
        "destination_city_code": d["destination_city_code"],
        "start_date": d["start_date"],
        "end_date": d["end_date"],
        "must_arrive_by": d.get("must_arrive_by"),
        "payer_preset": d["payer_preset"],
        "sponsor": next((p.data["name"] for p in payers if p.id == d.get("sponsor_payer_id")), None),
        "travellers": len(travellers),
        "by_origin": dict(by_origin),
        "pax_types": dict(pax_types),
        "households": len(households),
        "pays_own": [t.data["full_name"] for t in travellers if t.data.get("pays_own")],
        "notes": [f'{t.data["full_name"]}: {t.data["notes"]}' for t in travellers if t.data.get("notes")],
        "brief": d.get("brief"),
        "quotes": [{"quote_id": q.id, "status": q.status, "total_inr": q.total_paise // 100} for q in quotes[:3]],
        "open_changes": [{"change_id": c.id, "status": c.status, "kind": c.kind} for c in changes],
    }


@tool("get_trip", "Look up a trip: dates, destination, must-arrive-by time, travellers by origin city, who pays "
      "(the payer preset), notes, and existing quotes and open changes. Call this first.", "read", GetTripIn)
def get_trip(ctx: ToolContext, args: GetTripIn) -> ToolResult:
    snap = trip_snapshot(ctx.session, args.trip_id)
    origins = ", ".join(f"{n} from {o}" for o, n in snap["by_origin"].items())
    return ToolResult(snap, f"Read the trip: {snap['travellers']} travellers ({origins})")
