"""Experiences (a group dinner, a boat trip), mock. This shape is our own, not TBO's, and the README says so.

It follows the transfer mock: Search by city, date and pax; Book takes the ExperienceCode and date directly; Cancel is
free until 72 hours before the start, then 100%. Each experience has a daily capacity, so a date can be full.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from fastapi import APIRouter, Body

from .common import hotel_error, maybe_fail, timeout_after_commit, write_switch
from .state import STATE

router = APIRouter(prefix="/ExperienceAPI")

OK = {"Code": 200, "Description": "Successful"}
FREE_CANCEL_HOURS = 72


@dataclass(frozen=True)
class Experience:
    code: str
    city_code: str
    name: str
    starts: str  # HH:MM
    hours: float
    price: int  # INR a person
    capacity: int


EXPERIENCES = [
    Experience("GOI-CRUISE", "GOA-IN", "Sunset cruise on the Mandovi", "17:30", 2, 1200, 60),
    Experience("GOI-DINNER", "GOA-IN", "Beach shack group dinner", "20:00", 3, 1650, 80),
    Experience("GOI-SPICE", "GOA-IN", "Spice farm visit with lunch", "10:00", 4, 1400, 45),
    Experience("UDR-BOAT", "UDR-IN", "Lake Pichola boat ride", "17:00", 1, 900, 50),
    Experience("UDR-FOLK", "UDR-IN", "Folk dance evening at Bagore ki Haveli", "19:00", 1.5, 450, 60),
]


def seats_left(e: Experience, day: date) -> int:
    """Other groups have taken some places already: a fixed share for each day, plus what we booked."""
    share = int(hashlib.sha256(f"{e.code}:{day}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    ours = sum(b["PaxCount"] for b in STATE.experience_bookings.values()
               if b["ExperienceCode"] == e.code and b["ExperienceDate"] == day.isoformat()
               and b["BookingStatus"] == "Confirmed")
    return e.capacity - int(e.capacity * share * 0.75) - ours


@router.post("/Search")
def search(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Experience.Search", body)
    maybe_fail("Experience.Search")
    pax, day = int(body.get("PaxCount", 1)), date.fromisoformat(str(body["ExperienceDate"])[:10])
    return {"Status": OK, "ExperienceResult": [
        {"ExperienceCode": e.code, "Name": e.name, "StartsAt": e.starts, "Hours": e.hours,
         "Price": {"Currency": "INR", "TotalFare": float(e.price * pax), "PerPerson": float(e.price)},
         "CancellationPolicy": f"Free until {FREE_CANCEL_HOURS} hours before the start, then 100%"}
        for e in EXPERIENCES if e.city_code == body.get("CityCode") and seats_left(e, day) >= pax]}


@router.post("/Book")
def book(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Experience.Book", body)
    sw = write_switch("Experience.Book")
    e = next((x for x in EXPERIENCES if x.code == body.get("ExperienceCode")), None)
    if e is None:
        return hotel_error(422, "Unknown ExperienceCode")
    if not body.get("ClientReferenceId"):
        return hotel_error(422, "ClientReferenceId is required")
    day, pax = date.fromisoformat(str(body["ExperienceDate"])[:10]), int(body.get("PaxCount", 1))
    if (sw and sw.mode == "sold_out") or seats_left(e, day) < pax:
        return hotel_error(410, f"{e.name} is full on {day:%d %b}")
    price = pax * (e.price + (sw.amount if sw and sw.mode == "price_move" else 0))
    if body.get("TotalFare") is not None and abs(float(body["TotalFare"]) - price) > 0.5:
        return {"Status": {"Code": 409, "Description": "Price has changed. Search again."}, "TotalFare": float(price)}
    starts = datetime.combine(day, time.fromisoformat(e.starts))
    b = {"BookingId": f"EXB{STATE.next_id('experience.booking', 7_700_001)}",
         "ClientReferenceId": body["ClientReferenceId"], "BookingStatus": "Confirmed", "ExperienceCode": e.code,
         "Name": e.name, "ExperienceDate": day.isoformat(), "StartsAt": starts.isoformat(), "PaxCount": pax,
         "TotalFare": float(price),
         "FreeCancellationUntil": (starts - timedelta(hours=FREE_CANCEL_HOURS)).isoformat(),
         "CancellationCharge": None, "RefundAmount": None}
    STATE.experience_bookings[b["BookingId"]] = b
    timeout_after_commit("Experience.Book", sw)
    return {"Status": OK, **b}


def _find(body: dict[str, Any]) -> dict[str, Any] | None:
    if body.get("BookingId"):
        return STATE.experience_bookings.get(body["BookingId"])
    hits = [b for b in STATE.experience_bookings.values() if b["ClientReferenceId"] == body.get("ClientReferenceId")]
    return hits[-1] if hits else None


@router.post("/BookingDetail")
def booking_detail(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Experience.BookingDetail", body)
    maybe_fail("Experience.BookingDetail")
    b = _find(body)
    return {"Status": OK, "BookingDetail": dict(b)} if b else hotel_error(404, "No booking found")


@router.post("/Cancel")
def cancel(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Experience.Cancel", body)
    sw = write_switch("Experience.Cancel")
    b = _find({"BookingId": body.get("BookingId")})
    if b is None:
        return hotel_error(404, "No booking found")
    if b["BookingStatus"] == "Cancelled":
        return hotel_error(422, "Booking is already cancelled")
    charge = 0.0 if STATE.now <= datetime.fromisoformat(b["FreeCancellationUntil"]) else b["TotalFare"]
    b.update(BookingStatus="Cancelled", CancellationCharge=charge, RefundAmount=b["TotalFare"] - charge)
    timeout_after_commit("Experience.Cancel", sw)
    return {"Status": OK, "BookingId": b["BookingId"], "BookingStatus": "Cancelled", "CancellationCharge": charge,
            "RefundAmount": b["RefundAmount"]}
