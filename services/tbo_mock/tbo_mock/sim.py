"""Demo controls. Kept apart from the TBO-shaped API so nothing in GroupPilot can call them by accident."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from .state import STATE, FailSwitch

router = APIRouter(prefix="/sim", tags=["sim"])


class ClockIn(BaseModel):
    advance_minutes: int | None = None
    set_to: datetime | None = None


class FailIn(BaseModel):
    endpoint: str  # e.g. "Air.Ticket", "Hotel.Book", "Hotel.PreBook"
    mode: str  # error | timeout_after_commit | price_move | sold_out
    times: int = 1
    amount: int = 0


class FlightIn(BaseModel):
    airline: str
    number: str
    date: str  # YYYY-MM-DD


class PriceMoveIn(BaseModel):
    key: str  # a hotel BookingCode, or a flight key such as "6E2134@2027-01-14"
    amount: int


@router.post("/reset")
def reset() -> dict[str, Any]:
    STATE.reset()
    return {"ok": True, "now": STATE.now.isoformat()}


@router.get("/state")
def state() -> dict[str, Any]:
    return {
        "now": STATE.now.isoformat(),
        "fail_switches": [sw.__dict__ for sw in STATE.fail_switches],
        "price_moves": STATE.price_moves,
        "cancelled_flights": sorted(STATE.cancelled_flights),
        "bookings": len(STATE.bookings),
        "calls": len(STATE.calls),
    }


@router.get("/calls")
def calls(limit: int = 50) -> list[dict[str, Any]]:
    return STATE.calls[-limit:]


@router.post("/clock")
def clock(body: ClockIn) -> dict[str, Any]:
    if body.set_to:
        STATE.now = body.set_to
    if body.advance_minutes:
        STATE.advance(body.advance_minutes)
    return {"now": STATE.now.isoformat()}


@router.post("/fail-next")
def fail_next(body: FailIn) -> dict[str, Any]:
    STATE.fail_switches.append(FailSwitch(body.endpoint, body.mode, body.times, body.amount))
    return {"ok": True, "armed": len(STATE.fail_switches)}


@router.post("/cancel-flight")
def cancel_flight(body: FlightIn) -> dict[str, Any]:
    """Marks a flight cancelled. Builder 1 turns this into airline-initiated cancellations on held and ticketed PNRs."""
    STATE.cancelled_flights.add(f"{body.airline}{body.number}@{body.date}")
    return {"ok": True, "cancelled": sorted(STATE.cancelled_flights)}


@router.post("/price-move")
def price_move(body: PriceMoveIn) -> dict[str, Any]:
    STATE.price_moves[body.key] = body.amount
    return {"ok": True}
