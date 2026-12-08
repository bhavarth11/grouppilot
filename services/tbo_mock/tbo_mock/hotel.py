"""TBO Hotel API v2.1, mock (TBOHolidays_HotelAPI): TBOHotelCodeList, HotelDetails, Search, PreBook, Book,
BookingDetail, Cancel.

Real limits modelled here:
- A group "block" is many separate bookings, each with its own cancellation policy and deadline.
- PreBook re-validates the price; it can come back different from Search.
- Refundable and non-refundable rate plans for every room type.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Body

from . import inventory as inv
from .common import NOT_BUILT, hotel_error, maybe_fail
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
    if plan == "R":
        deadline = datetime.combine(ci - timedelta(days=h.free_cancel_days), datetime.min.time())
        policies = [
            {"Index": "1", "FromDate": _fmt(STATE.now), "ChargeType": "Fixed", "CancellationCharge": 0.0},
            {"Index": "2", "FromDate": _fmt(deadline), "ChargeType": "Percentage", "CancellationCharge": 100.0},
        ]
        last_deadline = _fmt(deadline - timedelta(seconds=1))
    else:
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
            if rooms > r.rooms or any(int(p.get("Adults", 2)) > r.max_adults for p in pax_rooms):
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
    if STATE.take_switch("Hotel.PreBook", modes=("sold_out",)):
        return hotel_error(201, "Room no longer available")
    offer = room_offer(h, r, parsed["plan"], parsed["check_in"], parsed["check_out"], parsed["rooms"], delta)
    return {"Status": OK, "HotelResult": [{"HotelCode": h.code, "Currency": "INR", "Rooms": [offer]}],
            "IsPriceChanged": delta != 0,
            "ValidationInfo": {"PanMandatory": False, "PassportMandatory": False, "SamePaxNameAllowed": True}}


@router.post("/Book")
def book(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Hotel.Book", body)
    return hotel_error(501, f"Book: {NOT_BUILT}")


@router.post("/BookingDetail")
def booking_detail(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Hotel.BookingDetail", body)
    return hotel_error(501, f"BookingDetail: {NOT_BUILT}")


@router.post("/Cancel")
def cancel(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Hotel.Cancel", body)
    return hotel_error(501, f"Cancel: {NOT_BUILT}")
