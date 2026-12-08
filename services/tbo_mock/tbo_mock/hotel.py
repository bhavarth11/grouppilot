"""TBO Hotel API v2.1, mock (TBOHolidays_HotelAPI): TBOHotelCodeList, HotelDetails, Search, PreBook, Book,
BookingDetail, Cancel.

Real limits modelled here:
- A group "block" is many separate bookings, each with its own cancellation policy and deadline.
- PreBook re-validates the price; it can come back different from Search.
- Refundable and non-refundable rate plans for every room type.
- Book must carry the TotalFare PreBook returned; if the price moved since, Book is refused.
- TBO has no idempotency keys: a second Book with the same references makes a second booking. After a timeout,
  look it up with BookingDetail (by our BookingReferenceId) before retrying.
- Cancel charges by the CancelPolicies the room was sold with, at the time of the cancel.
- Each hotel sells a fixed number of rooms of each type per night.

Our own approximations: status codes other than 200/201 on the write side are ours (404 not found, 409 price
changed, 410 sold out, 422 bad request), and BookingDetail also accepts ClientReferenceId.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Body

from . import inventory as inv
from .common import hotel_error, maybe_fail, timeout_after_commit, write_switch
from .state import STATE

router = APIRouter(prefix="/TBOHolidays_HotelAPI")

OK = {"Code": 200, "Description": "Successful"}
NON_REFUNDABLE_DISCOUNT = 0.88


def gst(nightly: int) -> float:
    """GST on hotel rooms as modelled here: 5% up to INR 7,500 a night, 18% above."""
    return 0.05 if nightly <= 7500 else 0.18


def _nights(check_in: date, check_out: date) -> list[date]:
    return [check_in + timedelta(days=i) for i in range((check_out - check_in).days)]


def _booking_code(h: inv.HotelTemplate, r: inv.RoomTemplate, plan: str, ci: date, co: date, rooms: int) -> str:
    return f"{h.code}!TB!{r.code}!{plan}!{ci.isoformat()}!{co.isoformat()}!{rooms}"


def parse_booking_code(code: str) -> dict[str, Any] | None:
    try:
        hotel, _, room, plan, ci, co, rooms = code.split("!")
        return {"hotel": hotel, "room": room, "plan": plan, "check_in": date.fromisoformat(ci),
                "check_out": date.fromisoformat(co), "rooms": int(rooms)}
    except ValueError:
        return None


def _fmt(dt: datetime) -> str:
    return dt.strftime("%d-%m-%Y %H:%M:%S")


def room_offer(h: inv.HotelTemplate, r: inv.RoomTemplate, plan: str, ci: date, co: date, rooms: int,
               delta: int = 0) -> dict[str, Any]:
    nights = _nights(ci, co)
    factor = 1.0 if plan == "R" else NON_REFUNDABLE_DISCOUNT
    day_rates = [int(round(inv.hotel_rate(h, r, n) * factor, -1)) for n in nights]
    base = sum(day_rates) * rooms + delta
    tax = int(round(sum(dr * gst(dr) for dr in day_rates) * rooms))
    deadline = datetime.combine(ci - timedelta(days=h.free_cancel_days), datetime.min.time())
    if plan == "R" and STATE.now < deadline:
        policies = [
            {"Index": "1", "FromDate": _fmt(STATE.now), "ChargeType": "Fixed", "CancellationCharge": 0.0},
            {"Index": "2", "FromDate": _fmt(deadline), "ChargeType": "Percentage", "CancellationCharge": 100.0},
        ]
        last_deadline = _fmt(deadline - timedelta(seconds=1))
    else:  # non-refundable, or a refundable rate sold after its free-cancellation deadline
        policies = [{"Index": "1", "FromDate": _fmt(STATE.now), "ChargeType": "Percentage", "CancellationCharge": 100.0}]
        last_deadline = _fmt(STATE.now)
    return {
        "Name": [r.name] * rooms,
        "BookingCode": _booking_code(h, r, plan, ci, co, rooms),
        "Inclusion": "Breakfast" + ("" if plan == "R" else ", non-refundable"),
        "DayRates": [[{"BasePrice": float(dr)} for dr in day_rates]] * rooms,
        "TotalFare": float(base + tax),
        "TotalTax": float(tax),
        "RoomPromotion": [],
        "CancelPolicies": policies,
        "LastCancellationDeadline": last_deadline,
        "MealType": "BreakFast",
        "IsRefundable": plan == "R",
        "WithTransfers": False,
    }


@router.post("/TBOHotelCodeList")
def hotel_code_list(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Hotel.TBOHotelCodeList", body)
    hotels = inv.hotels_in(body.get("CityCode", ""))
    return {"Status": OK, "Hotels": [{"HotelCode": h.code, "HotelName": h.name, "HotelRating": f"{h.stars}Star",
                                      "CityName": h.city} for h in hotels]}


@router.post("/HotelDetails")
def hotel_details(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Hotel.HotelDetails", body)
    codes = [c.strip() for c in str(body.get("Hotelcodes") or body.get("HotelCodes") or "").split(",") if c.strip()]
    details = []
    for code in codes:
        h = inv.hotel_by_code(code)
        if h:
            details.append({"HotelCode": h.code, "HotelName": h.name, "HotelRating": h.stars, "CityName": h.city,
                            "Address": f"{h.area}, {h.city}", "Description": h.notes,
                            "HotelFacilities": [h.notes]})
    return {"Status": OK, "HotelDetails": details}


@router.post("/Search")
def search(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Hotel.Search", body)
    maybe_fail("Hotel.Search")
    try:
        ci, co = date.fromisoformat(body["CheckIn"]), date.fromisoformat(body["CheckOut"])
    except (KeyError, ValueError):
        return hotel_error(400, "CheckIn and CheckOut must be YYYY-MM-DD")
    if co <= ci:
        return hotel_error(400, "CheckOut must be after CheckIn")
    pax_rooms = body.get("PaxRooms") or [{"Adults": 2, "Children": 0, "ChildrenAges": []}]
    rooms = len(pax_rooms)
    codes = [c.strip() for c in str(body.get("HotelCodes", "")).split(",") if c.strip()]
    refundable_only = bool((body.get("Filters") or {}).get("Refundable"))
    results = []
    for code in codes:
        h = inv.hotel_by_code(code)
        if h is None:
            continue
        offers = []
        for r in h.rooms:
            left = rooms_left({"room": r.code, "check_in": ci, "check_out": co}, h, r)
            if rooms > left or any(int(p.get("Adults", 2)) > r.max_adults for p in pax_rooms):
                continue
            for plan in ("R",) if refundable_only else ("R", "N"):
                offers.append(room_offer(h, r, plan, ci, co, rooms))
        if offers:
            results.append({"HotelCode": h.code, "Currency": "INR", "Rooms": offers})
    if not results:
        return {"Status": {"Code": 201, "Description": "No Available rooms for given criteria"}, "HotelResult": []}
    return {"Status": OK, "HotelResult": results}


@router.post("/PreBook")
def prebook(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Re-validates a BookingCode and returns the current price, which can differ from Search."""
    STATE.log_call("Hotel.PreBook", body)
    maybe_fail("Hotel.PreBook")
    code = body.get("BookingCode", "")
    parsed = parse_booking_code(code)
    h = inv.hotel_by_code(parsed["hotel"]) if parsed else None
    r = next((x for x in h.rooms if x.code == parsed["room"]), None) if h else None
    if not parsed or h is None or r is None:
        return hotel_error(400, "Invalid BookingCode")
    delta = STATE.price_moves.get(code, 0)
    sw = STATE.take_switch("Hotel.PreBook", modes=("price_move",))
    if sw:
        delta += sw.amount
    if STATE.take_switch("Hotel.PreBook", modes=("sold_out",)) or rooms_left(parsed, h, r) < parsed["rooms"]:
        return hotel_error(201, "Room no longer available")
    offer = room_offer(h, r, parsed["plan"], parsed["check_in"], parsed["check_out"], parsed["rooms"], delta)
    return {"Status": OK, "HotelResult": [{"HotelCode": h.code, "Currency": "INR", "Rooms": [offer]}],
            "IsPriceChanged": delta != 0,
            "ValidationInfo": {"PanMandatory": False, "PassportMandatory": False, "SamePaxNameAllowed": True}}


def _room_nights(code: dict[str, Any], h: inv.HotelTemplate) -> list[str]:
    return [f"{h.code}!{code['room']}!{n.isoformat()}" for n in _nights(code["check_in"], code["check_out"])]


def rooms_left(code: dict[str, Any], h: inv.HotelTemplate, r: inv.RoomTemplate) -> int:
    return min(r.rooms - STATE.rooms_sold.get(k, 0) for k in _room_nights(code, h))


def _parse_fmt(s: str) -> datetime:
    return datetime.strptime(s, "%d-%m-%Y %H:%M:%S")


def cancel_charge(b: dict[str, Any]) -> int:
    """The charge for cancelling now, from the policy in force: the last one whose FromDate has passed."""
    in_force = [p for p in b["CancelPolicies"] if _parse_fmt(p["FromDate"]) <= STATE.now]
    if not in_force:
        return 0
    p = max(in_force, key=lambda x: _parse_fmt(x["FromDate"]))
    if p["ChargeType"] == "Fixed":
        return min(int(p["CancellationCharge"]), int(b["TotalFare"]))
    return int(round(b["TotalFare"] * float(p["CancellationCharge"]) / 100))


def _detail(b: dict[str, Any]) -> dict[str, Any]:
    return {k: b[k] for k in (
        "ConfirmationNumber", "BookingId", "BookingReferenceId", "ClientReferenceId", "BookingStatus", "HotelCode",
        "HotelName", "BookingCode", "RoomName", "NoOfRooms", "CheckIn", "CheckOut", "TotalFare", "TotalTax",
        "IsRefundable", "CancelPolicies", "LastCancellationDeadline", "CustomerDetails", "BookingDate",
        "CancellationCharge", "RefundAmount",
    )}


@router.post("/Book")
def book(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Books a BookingCode at the TotalFare PreBook returned. One CustomerDetails entry per room."""
    STATE.log_call("Hotel.Book", body)
    sw = write_switch("Hotel.Book")
    code = body.get("BookingCode", "")
    parsed = parse_booking_code(code)
    h = inv.hotel_by_code(parsed["hotel"]) if parsed else None
    r = next((x for x in h.rooms if x.code == parsed["room"]), None) if h else None
    if not parsed or h is None or r is None:
        return hotel_error(422, "Invalid BookingCode")
    customers = body.get("CustomerDetails") or []
    if len(customers) != parsed["rooms"]:
        return hotel_error(422, f"CustomerDetails must have one entry per room ({parsed['rooms']})")
    for room in customers:
        names = room.get("CustomerNames") or []
        if not names or not all(n.get("FirstName") and n.get("LastName") for n in names):
            return hotel_error(422, "Every room needs at least one guest with FirstName and LastName")
    if not body.get("BookingReferenceId") and not body.get("ClientReferenceId"):
        return hotel_error(422, "BookingReferenceId or ClientReferenceId is required")
    if (sw and sw.mode == "sold_out") or rooms_left(parsed, h, r) < parsed["rooms"]:
        return hotel_error(410, "Room no longer available")
    delta = STATE.price_moves.get(code, 0) + (sw.amount if sw and sw.mode == "price_move" else 0)
    offer = room_offer(h, r, parsed["plan"], parsed["check_in"], parsed["check_out"], parsed["rooms"], delta)
    sent = body.get("TotalFare")
    if sent is None or abs(float(sent) - offer["TotalFare"]) > 0.5:
        return {"Status": {"Code": 409, "Description": "Price has changed. Call PreBook again."},
                "IsPriceChanged": True, "TotalFare": offer["TotalFare"]}
    n = STATE.next_id("hotel.booking", 3_200_001)
    conf = f"TBOH{n}"
    b = {
        "ConfirmationNumber": conf, "BookingId": n, "BookingReferenceId": body.get("BookingReferenceId"),
        "ClientReferenceId": body.get("ClientReferenceId"), "BookingStatus": "Confirmed", "HotelCode": h.code,
        "HotelName": h.name, "BookingCode": code, "RoomName": r.name, "NoOfRooms": parsed["rooms"],
        "CheckIn": parsed["check_in"].isoformat(), "CheckOut": parsed["check_out"].isoformat(),
        "TotalFare": offer["TotalFare"], "TotalTax": offer["TotalTax"], "IsRefundable": offer["IsRefundable"],
        "CancelPolicies": offer["CancelPolicies"], "LastCancellationDeadline": offer["LastCancellationDeadline"],
        "CustomerDetails": customers, "BookingDate": STATE.now.isoformat(),
        "CancellationCharge": None, "RefundAmount": None,
    }
    STATE.hotel_bookings[conf] = b
    for k in _room_nights(parsed, h):
        STATE.rooms_sold[k] = STATE.rooms_sold.get(k, 0) + parsed["rooms"]
    timeout_after_commit("Hotel.Book", sw)
    return {"Status": OK, "ConfirmationNumber": conf, "BookingId": n, "BookingReferenceId": b["BookingReferenceId"],
            "ClientReferenceId": b["ClientReferenceId"], "BookingStatus": "Confirmed", "TotalFare": b["TotalFare"],
            "IsPriceChanged": False}


def _find(body: dict[str, Any]) -> dict[str, Any] | None:
    if body.get("ConfirmationNumber"):
        return STATE.hotel_bookings.get(body["ConfirmationNumber"])
    for field in ("BookingReferenceId", "ClientReferenceId"):
        if body.get(field):
            hits = [b for b in STATE.hotel_bookings.values() if b[field] == body[field]]
            return hits[-1] if hits else None
    return None


@router.post("/BookingDetail")
def booking_detail(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Hotel.BookingDetail", body)
    maybe_fail("Hotel.BookingDetail")
    b = _find(body)
    if b is None:
        return hotel_error(404, "No booking found")
    return {"Status": OK, "BookingDetail": _detail(b)}


@router.post("/Cancel")
def cancel(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Hotel.Cancel", body)
    sw = write_switch("Hotel.Cancel")
    b = _find({"ConfirmationNumber": body.get("ConfirmationNumber")})
    if b is None:
        return hotel_error(404, "No booking found")
    if b["BookingStatus"] == "Cancelled":
        return hotel_error(422, "Booking is already cancelled")
    charge = cancel_charge(b)
    b["BookingStatus"] = "Cancelled"
    b["CancellationCharge"] = charge
    b["RefundAmount"] = round(b["TotalFare"] - charge, 2)
    b["CancelledAt"] = STATE.now.isoformat()
    parsed = parse_booking_code(b["BookingCode"])
    h = inv.hotel_by_code(b["HotelCode"])
    if parsed and h:
        for k in _room_nights(parsed, h):
            STATE.rooms_sold[k] = max(0, STATE.rooms_sold.get(k, 0) - parsed["rooms"])
    timeout_after_commit("Hotel.Cancel", sw)
    return {"Status": OK, "ConfirmationNumber": b["ConfirmationNumber"], "BookingStatus": "Cancelled",
            "CancellationCharge": charge, "RefundAmount": b["RefundAmount"]}
