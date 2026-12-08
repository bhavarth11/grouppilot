"""Transfers, mock. TBO sells transfers too, but we have not checked its transfer API's field names,
so this shape is our own and says so in the README.

Book takes a TransferCode and date directly (no TraceId), so a booking made from an older quote still works.
Cancel is free until 24 hours before pickup, then 100%, as the search result says. Like TBO's own APIs there
are no idempotency keys: look a booking up with BookingDetail (by ClientReferenceId) after a timeout.
"""

from __future__ import annotations

import math
from datetime import datetime, time, timedelta
from typing import Any

from fastapi import APIRouter, Body

from . import inventory as inv
from .common import hotel_error, maybe_fail, timeout_after_commit, write_switch
from .state import STATE

router = APIRouter(prefix="/TransferAPI")

OK = {"Code": 200, "Description": "Successful"}
FREE_CANCEL_HOURS = 24
DEFAULT_PICKUP = time(12, 0)


@router.post("/Search")
def search(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Transfer.Search", body)
    maybe_fail("Transfer.Search")
    pax = int(body.get("PaxCount", 1))
    trace = STATE.new_trace()
    results = []
    for n, t in enumerate(inv.transfers_in(body.get("CityCode", "")), start=1):
        vehicles = math.ceil(pax / t.seats)
        results.append({
            "ResultIndex": f"TR{n}",
            "TransferCode": t.code,
            "Vehicle": t.vehicle,
            "MaxPax": t.seats,
            "VehiclesNeeded": vehicles,
            "Price": {"Currency": "INR", "TotalFare": float(vehicles * t.price), "PerVehicle": float(t.price)},
            "CancellationPolicy": "Free until 24 hours before pickup, then 100%",
            "PickUp": body.get("PickUp") or {"Type": "Airport"},
            "DropOff": body.get("DropOff") or {"Type": "HotelZone"},
        })
        trace.results[f"TR{n}"] = {"transfer": t, "vehicles": vehicles}
    return {"Status": OK, "TraceId": trace.trace_id, "TransferResult": results}


def _detail(b: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in b.items() if not k.startswith("_")}


@router.post("/Book")
def book(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """TransferCode, TransferDate (YYYY-MM-DD), optional PickUpTime (HH:MM), PaxCount, LeadPax, ClientReferenceId,
    TotalFare (must match the current price)."""
    STATE.log_call("Transfer.Book", body)
    sw = write_switch("Transfer.Book")
    t = next((x for x in inv.TRANSFERS if x.code == body.get("TransferCode")), None)
    if t is None:
        return hotel_error(422, "Unknown TransferCode")
    try:
        day = datetime.fromisoformat(str(body["TransferDate"])[:10]).date()
        hh, mm = (str(body.get("PickUpTime") or DEFAULT_PICKUP.strftime("%H:%M"))).split(":")[:2]
        pickup = datetime.combine(day, time(int(hh), int(mm)))
    except (KeyError, ValueError):
        return hotel_error(422, "TransferDate must be YYYY-MM-DD and PickUpTime HH:MM")
    lead = body.get("LeadPax") or {}
    if not lead.get("FirstName") or not lead.get("LastName"):
        return hotel_error(422, "LeadPax needs FirstName and LastName")
    if not body.get("ClientReferenceId"):
        return hotel_error(422, "ClientReferenceId is required")
    if sw and sw.mode == "sold_out":
        return hotel_error(410, "No vehicles left for this slot")
    pax = int(body.get("PaxCount", 1))
    vehicles = math.ceil(pax / t.seats)
    price = vehicles * (t.price + (sw.amount if sw and sw.mode == "price_move" else 0))
    if body.get("TotalFare") is not None and abs(float(body["TotalFare"]) - price) > 0.5:
        return {"Status": {"Code": 409, "Description": "Price has changed. Search again."}, "TotalFare": float(price)}
    n = STATE.next_id("transfer.booking", 5_500_001)
    b = {"BookingId": f"TRB{n}", "ClientReferenceId": body["ClientReferenceId"], "BookingStatus": "Confirmed",
         "TransferCode": t.code, "Vehicle": t.vehicle, "VehiclesBooked": vehicles, "PaxCount": pax,
         "PickUpAt": pickup.isoformat(), "LeadPax": lead, "TotalFare": float(price),
         "FreeCancellationUntil": (pickup - timedelta(hours=FREE_CANCEL_HOURS)).isoformat(),
         "BookingDate": STATE.now.isoformat(), "CancellationCharge": None, "RefundAmount": None}
    STATE.transfer_bookings[b["BookingId"]] = b
    timeout_after_commit("Transfer.Book", sw)
    return {"Status": OK, "BookingId": b["BookingId"], "BookingStatus": "Confirmed", "TotalFare": b["TotalFare"],
            "ClientReferenceId": b["ClientReferenceId"]}


def _find(body: dict[str, Any]) -> dict[str, Any] | None:
    if body.get("BookingId"):
        return STATE.transfer_bookings.get(body["BookingId"])
    if body.get("ClientReferenceId"):
        hits = [b for b in STATE.transfer_bookings.values() if b["ClientReferenceId"] == body["ClientReferenceId"]]
        return hits[-1] if hits else None
    return None


@router.post("/BookingDetail")
def booking_detail(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Transfer.BookingDetail", body)
    maybe_fail("Transfer.BookingDetail")
    b = _find(body)
    if b is None:
        return hotel_error(404, "No booking found")
    return {"Status": OK, "BookingDetail": _detail(b)}


@router.post("/Cancel")
def cancel(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Transfer.Cancel", body)
    sw = write_switch("Transfer.Cancel")
    b = _find({"BookingId": body.get("BookingId")})
    if b is None:
        return hotel_error(404, "No booking found")
    if b["BookingStatus"] == "Cancelled":
        return hotel_error(422, "Booking is already cancelled")
    free = STATE.now <= datetime.fromisoformat(b["FreeCancellationUntil"])
    charge = 0.0 if free else b["TotalFare"]
    b.update(BookingStatus="Cancelled", CancellationCharge=charge, RefundAmount=b["TotalFare"] - charge,
             CancelledAt=STATE.now.isoformat())
    timeout_after_commit("Transfer.Cancel", sw)
    return {"Status": OK, "BookingId": b["BookingId"], "BookingStatus": "Cancelled",
            "CancellationCharge": charge, "RefundAmount": b["RefundAmount"]}
