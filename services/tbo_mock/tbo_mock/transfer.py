"""Transfers, mock. TBO sells transfers too, but we have not checked its transfer API's field names,
so this shape is our own and says so in the README."""

from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, Body

from . import inventory as inv
from .common import NOT_BUILT, hotel_error, maybe_fail
from .state import STATE

router = APIRouter(prefix="/TransferAPI")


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
    return {"Status": {"Code": 200, "Description": "Successful"}, "TraceId": trace.trace_id, "TransferResult": results}


@router.post("/Book")
def book(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Transfer.Book", body)
    return hotel_error(501, f"Transfer Book: {NOT_BUILT}")


@router.post("/Cancel")
def cancel(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Transfer.Cancel", body)
    return hotel_error(501, f"Transfer Cancel: {NOT_BUILT}")
