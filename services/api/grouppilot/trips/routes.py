"""HTTP routes for trips, quotes and the guest link. Builder 2 owns this folder."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import models as m
from ..core.db import get_session
from ..tools.trip import trip_snapshot
from . import guest, progress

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
        for t in s.query(m.Traveller).filter_by(trip_id=trip_id).order_by(m.Traveller.id) if t.status != "waitlist"]
    return snap


@router.get("/quotes/{quote_id}")
def get_quote(quote_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    q = s.get(m.Quote, quote_id)
    if q is None:
        raise HTTPException(404, f"No quote {quote_id}")
    return q.data


@router.get("/trips/{trip_id}/quote")
def latest_quote(trip_id: str, s: Session = Depends(get_session)) -> dict[str, Any] | None:
    q = (s.query(m.Quote).filter(m.Quote.trip_id == trip_id, m.Quote.status.notin_(("superseded", "option")))
         .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())
    return q.data if q else None


class PresetIn(BaseModel):
    payer_preset: guest.PayerPreset


@router.get("/payer-presets")
def payer_presets() -> list[dict[str, str]]:
    return [{"id": p, "label": guest.PRESET_LABELS[p]} for p in guest.PRESETS]


@router.put("/trips/{trip_id}/payer-preset")
def put_payer_preset(trip_id: str, body: PresetIn, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Switch who pays. Re-prices the draft quote with the same items and bumps the trip version."""
    try:
        return guest.set_payer_preset(s, trip_id, body.payer_preset)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/trips/{trip_id}/guest-links")
def get_guest_links(trip_id: str, s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    if s.get(m.Trip, trip_id) is None:
        raise HTTPException(404, f"No trip {trip_id}")
    return guest.guest_links(s, trip_id)


class PayIn(BaseModel):
    amount_paise: int | None = Field(default=None, gt=0, description="Leave empty to pay everything due")


@router.get("/guest/{token}")
def guest_view(token: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    try:
        return guest.guest_view(s, token)
    except guest.GuestNotFound as e:
        raise HTTPException(404, str(e)) from e


@router.post("/guest/{token}/pay")
def guest_pay(token: str, body: PayIn | None = None, s: Session = Depends(get_session)) -> dict[str, Any]:
    """A mock payment: records a payment line against the household's wallet. No money moves."""
    try:
        return guest.pay(s, token, body.amount_paise if body else None)
    except guest.GuestNotFound as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/trips/{trip_id}/changes")
def list_changes(trip_id: str, s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return progress.changes(s, trip_id)


@router.get("/trips/{trip_id}/changes/{change_id}/progress")
def change_progress(trip_id: str, change_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Each op of the change with its execution step's status. The trip page polls this while it executes."""
    try:
        return progress.progress(s, trip_id, change_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
