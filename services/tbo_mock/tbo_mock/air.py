"""TBO Air API, mock. Method names follow TBO's Air API (Authenticate, Search, FareQuote, Book, Ticket,
GetBookingDetails, SendChangeRequest, GetChangeRequestStatus, ReleasePNRRequest, GetCancellationCharges).

Real limits modelled here:
- Search shows at most 9 seats per flight (TBO reports NoOfSeatAvailable up to 9).
- Low-cost carriers (IsLCC) cannot be held: Book is rejected and they are ticketed directly.
- Full-service carriers can be held until LastTicketDate.
- A TraceId expires 15 minutes after Search.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Body

from . import inventory as inv
from .common import NOT_BUILT, air_error, maybe_fail, token_error
from .state import STATE

router = APIRouter()

SHARED = "/SharedServices/SharedData.svc/rest"
AIR = "/BookingEngineService_Air/AirService.svc/rest"

CHILD_FACTOR = 0.75
INFANT_FARE = 1500


def _tax(base: int) -> int:
    return int(round(base * 0.12 + 650, -1))


def _fare_block(adult_base: int, adults: int, children: int, infants: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    child_base = int(round(adult_base * CHILD_FACTOR, -1))
    breakdown = []
    total_base = total_tax = 0
    for pax_type, count, base in ((1, adults, adult_base), (2, children, child_base), (3, infants, INFANT_FARE)):
        if count <= 0:
            continue
        tax = _tax(base) if pax_type != 3 else 300
        breakdown.append({"Currency": "INR", "PassengerType": pax_type, "PassengerCount": count,
                          "BaseFare": base * count, "Tax": tax * count})
        total_base += base * count
        total_tax += tax * count
    published = total_base + total_tax
    fare = {
        "Currency": "INR",
        "BaseFare": total_base,
        "Tax": total_tax,
        "OtherCharges": 0,
        "PublishedFare": published,
        "OfferedFare": int(round(published * 0.985)),  # agent net after a 1.5% commission
        "CommissionEarned": published - int(round(published * 0.985)),
    }
    return fare, breakdown


def _last_ticket_date(dep: datetime) -> str:
    ltd = min(dep - timedelta(days=2), STATE.now + timedelta(days=3))
    return ltd.replace(hour=23, minute=59, second=0).isoformat()


def _result(idx: str, t: inv.FlightTemplate, dep: datetime, arr: datetime, base: int,
            adults: int, children: int, infants: int) -> dict[str, Any]:
    airline = inv.AIRLINES[t.airline]
    fare, breakdown = _fare_block(base, adults, children, infants)
    key = f"{t.airline}{t.number}@{dep.date().isoformat()}"
    return {
        "ResultIndex": idx,
        "Source": 6 if airline["lcc"] else 4,
        "IsLCC": airline["lcc"],
        "IsRefundable": True,
        "AirlineRemark": "",
        "Fare": fare,
        "FareBreakdown": breakdown,
        "Segments": [[{
            "Airline": {"AirlineCode": t.airline, "AirlineName": airline["name"],
                        "FlightNumber": t.number, "FareClass": "R" if airline["lcc"] else "Y"},
            "NoOfSeatAvailable": min(t.seats, 9),
            "Origin": {"Airport": {"AirportCode": t.origin, "CityName": inv.AIRPORTS[t.origin]},
                       "DepTime": dep.isoformat()},
            "Destination": {"Airport": {"AirportCode": t.destination, "CityName": inv.AIRPORTS[t.destination]},
                            "ArrTime": arr.isoformat()},
            "Duration": t.minutes,
            "StopOver": False,
        }]],
        "LastTicketDate": None if airline["lcc"] else _last_ticket_date(dep),
        "ValidatingAirline": t.airline,
        "MiniFareRules": [[{
            "JourneyPoints": f"{t.origin}-{t.destination}",
            "Type": "Cancellation",
            "Details": "INR 3500 per passenger up to 4 hours before departure" if airline["lcc"]
            else "INR 3000 per passenger up to 2 hours before departure",
        }]],
        "_FlightKey": key,  # mock-only helper, not part of TBO's shape
    }


@router.post(f"{SHARED}/Authenticate")
def authenticate(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Authenticate", {k: v for k, v in body.items() if k != "Password"})
    if not body.get("ClientId") or not body.get("UserName"):
        return {"Status": 2, "TokenId": None, "Error": {"ErrorCode": 1, "ErrorMessage": "ClientId and UserName are required"}}
    return {
        "Status": 1,
        "TokenId": STATE.new_token(),
        "Error": {"ErrorCode": 0, "ErrorMessage": ""},
        "Member": {"FirstName": "Demo", "LastName": "Agent", "AgencyId": 50105, "LoginName": body["UserName"]},
    }


@router.post(f"{AIR}/Search")
def search(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Air.Search", body)
    if err := token_error(body.get("TokenId")):
        return err
    maybe_fail("Air.Search")
    seg = (body.get("Segments") or [{}])[0]
    origin, dest = seg.get("Origin"), seg.get("Destination")
    if origin not in inv.AIRPORTS or dest not in inv.AIRPORTS:
        return air_error(3, f"Unknown route {origin}-{dest}")
    day = date.fromisoformat(str(seg.get("PreferredDepartureTime", ""))[:10])
    adults, children, infants = int(body.get("AdultCount", 1)), int(body.get("ChildCount", 0)), int(body.get("InfantCount", 0))
    if adults + children > 9:
        return air_error(4, "A search can carry at most 9 passengers. Split the group into more searches and PNRs.")
    trace = STATE.new_trace()
    results = []
    for n, (t, dep, arr, base) in enumerate(inv.flights_for(origin, dest, day), start=1):
        key = f"{t.airline}{t.number}@{day.isoformat()}"
        if key in STATE.cancelled_flights:
            continue
        r = _result(f"OB{n}", t, dep, arr, base, adults, children, infants)
        trace.results[r["ResultIndex"]] = {"result": r, "pax": (adults, children, infants), "template": t,
                                           "dep": dep, "arr": arr, "base": base}
        results.append(r)
    return {"Response": {"ResponseStatus": 1, "Error": {"ErrorCode": 0, "ErrorMessage": ""},
                         "TraceId": trace.trace_id, "Origin": origin, "Destination": dest,
                         "Results": [results]}}


@router.post(f"{AIR}/FareQuote")
def fare_quote(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Re-prices one result. A price_move switch (or /sim/price-move on the flight key) changes the fare."""
    STATE.log_call("Air.FareQuote", body)
    if err := token_error(body.get("TokenId")):
        return err
    maybe_fail("Air.FareQuote")
    trace = STATE.get_trace(body.get("TraceId", ""))
    if trace is None:
        return air_error(5, "TraceId expired or not found. Search again.", body.get("TraceId"))
    hit = trace.results.get(body.get("ResultIndex", ""))
    if hit is None:
        return air_error(5, "ResultIndex not found for this TraceId.", trace.trace_id)
    t, dep, arr, base = hit["template"], hit["dep"], hit["arr"], hit["base"]
    key = f"{t.airline}{t.number}@{dep.date().isoformat()}"
    delta = STATE.price_moves.get(key, 0)
    sw = STATE.take_switch("Air.FareQuote", modes=("price_move",))
    if sw:
        delta += sw.amount
    r = _result(body["ResultIndex"], t, dep, arr, base + delta, *hit["pax"])
    return {"Response": {"ResponseStatus": 1, "Error": {"ErrorCode": 0, "ErrorMessage": ""},
                         "TraceId": trace.trace_id, "IsPriceChanged": delta != 0, "Results": r}}


def _not_built(name: str) -> dict[str, Any]:
    return air_error(501, f"{name}: {NOT_BUILT}")


@router.post(f"{AIR}/Book")
def book(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Holds a full-service PNR. Must reject IsLCC results: TBO says Book 'will not work for LCC airline
    because LCC airline is ticketed directly'."""
    STATE.log_call("Air.Book", body)
    return _not_built("Book")


@router.post(f"{AIR}/Ticket")
def ticket(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Air.Ticket", body)
    return _not_built("Ticket")


@router.post(f"{AIR}/GetBookingDetails")
def get_booking_details(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Air.GetBookingDetails", body)
    return _not_built("GetBookingDetails")


@router.post(f"{AIR}/SendChangeRequest")
def send_change_request(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Air.SendChangeRequest", body)
    return _not_built("SendChangeRequest")


@router.post(f"{AIR}/GetChangeRequestStatus")
def get_change_request_status(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Air.GetChangeRequestStatus", body)
    return _not_built("GetChangeRequestStatus")


@router.post(f"{AIR}/ReleasePNRRequest")
def release_pnr(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Air.ReleasePNRRequest", body)
    return _not_built("ReleasePNRRequest")


@router.post(f"{AIR}/GetCancellationCharges")
def get_cancellation_charges(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Air.GetCancellationCharges", body)
    return _not_built("GetCancellationCharges")
