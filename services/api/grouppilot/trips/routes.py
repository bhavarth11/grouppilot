"""HTTP routes for trips, quotes and the guest link. Builder 2 owns this folder."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core import models as m
from ..core.db import get_session
from ..tools.trip import trip_snapshot

router = APIRouter(tags=["trips"])


@router.get("/trips")
def list_trips(s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    out = []
    for t in s.query(m.Trip).order_by(m.Trip.id):
        n = s.query(m.Traveller).filter_by(trip_id=t.id, status="active").count()
        out.append({"trip_id": t.id, "name": t.data["name"], "kind": t.data["kind"], "status": t.status,
                    "start_date": t.data["start_date"], "travellers": n, "destination": t.data["destination"]})
    return out


@router.get("/trips/{trip_id}")
def get_trip(trip_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    try:
        snap = trip_snapshot(s, trip_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    hh = {h.id: h.data for h in s.query(m.Household).filter_by(trip_id=trip_id)}
    snap["traveller_list"] = [
        {"id": t.id, "name": t.data["full_name"], "origin": t.origin, "household": hh.get(t.household_id, {}).get("name"),
         "pax_type": t.data.get("pax_type", "adult"), "pays_own": t.data.get("pays_own", False), "status": t.status}
        for t in s.query(m.Traveller).filter_by(trip_id=trip_id).order_by(m.Traveller.id)]
    return snap


@router.get("/quotes/{quote_id}")
def get_quote(quote_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    q = s.get(m.Quote, quote_id)
    if q is None:
        raise HTTPException(404, f"No quote {quote_id}")
    return q.data


@router.get("/trips/{trip_id}/quote")
def latest_quote(trip_id: str, s: Session = Depends(get_session)) -> dict[str, Any] | None:
    q = (s.query(m.Quote).filter(m.Quote.trip_id == trip_id, m.Quote.status != "superseded")
         .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())
    return q.data if q else None


@router.get("/guest/{token}")
def guest_view(token: str) -> dict[str, Any]:
    raise HTTPException(501, "Guest link: builder 2, 11-13 Dec.")
