"""TBO Air API, mock. Method names follow TBO's Air API (Authenticate, Search, FareQuote, Book, Ticket,
GetBookingDetails, SendChangeRequest, GetChangeRequestStatus, ReleasePNRRequest, GetCancellationCharges).

Real limits modelled here:
- Search shows at most 9 seats per flight (TBO reports NoOfSeatAvailable up to 9).
- At most 9 passengers (adults + children) per search, and so per PNR.
- Low-cost carriers (IsLCC) cannot be held: Book is rejected and they are ticketed directly. TBO's docs say Book
  "will not work for LCC airline because LCC airline is ticketed directly".
- Full-service carriers are held with Book until LastTicketDate, then ticketed with Ticket(PNR, BookingId).
  A hold that passes LastTicketDate is released by the airline.
- LCC fares book and ticket in one Ticket call that carries TraceId, ResultIndex and the passengers.
- Book and Ticket can come back with IsPriceChanged = true; nothing is booked until the caller accepts the new
  fare (TBO's Ticket takes IsPriceChangeAccepted for that).
- TBO has no idempotency keys: sending Book or Ticket twice makes two bookings. After a timeout, look the
  booking up with GetBookingDetails (by BookingId, PNR or TraceId) before retrying.
- Cancelling a ticket is an offline change request: SendChangeRequest, then poll GetChangeRequestStatus.
- A TraceId expires 15 minutes after Search.

Where the mock is our own approximation (say so if you show it to TBO):
- Booking "Status" is text (Hold, Ticketed, Released, Cancelled) rather than TBO's numeric codes.
- Error codes 10 and up are ours. Change requests complete 30 demo minutes after they are raised.
- Cancellation charges follow the MiniFareRules text shown in Search; refunds are paid fare minus the charge.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Body

from . import inventory as inv
from .common import air_error, maybe_fail, timeout_after_commit, token_error, write_switch
from .state import STATE

router = APIRouter()

SHARED = "/SharedServices/SharedData.svc/rest"
AIR = "/BookingEngineService_Air/AirService.svc/rest"

CHILD_FACTOR = 0.75
INFANT_FARE = 1500


def seats_left(key: str, t: inv.FlightTemplate) -> int:
    return t.seats - STATE.seats_sold.get(key, 0)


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
            "NoOfSeatAvailable": max(0, min(seats_left(key, t), 9)),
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
        if key in STATE.cancelled_flights or seats_left(key, t) < adults + children:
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




# ---------------------------------------------------------------------------------------------------------
# Write side
# ---------------------------------------------------------------------------------------------------------

# Mock-only error codes (TBO's own codes are not public to us yet).
E_LCC_BOOK = 10
E_SOLD_OUT = 11
E_PASSENGERS = 12
E_NOT_FOUND = 13
E_STATE = 14
E_FLIGHT_CANCELLED = 15
E_CHANGE_REQUEST = 16

# From the MiniFareRules text in Search: a fixed charge per passenger until a cut-off before departure.
CANCEL_CHARGE = {True: 3500, False: 3000}  # IsLCC -> INR per adult or child
CANCEL_CUTOFF_HOURS = {True: 4, False: 2}
CHANGE_REQUEST_MINUTES = 30

# TBO's change request enums (SendChangeRequest / GetChangeRequestStatus).
REQUEST_FULL_CANCEL, REQUEST_PARTIAL_CANCEL, REQUEST_REISSUE = 1, 2, 3
CR_UNASSIGNED, CR_ACKNOWLEDGED, CR_COMPLETED, CR_REJECTED = 1, 3, 4, 5


def _ok(inner: dict[str, Any], trace_id: str | None = None) -> dict[str, Any]:
    return {"Response": {"ResponseStatus": 1, "Error": {"ErrorCode": 0, "ErrorMessage": ""},
                         "TraceId": trace_id, "Response": inner}}


def _pax_fare(base: int, pax_type: int) -> dict[str, int]:
    """Fare for one passenger of a type, the same arithmetic as Search's FareBreakdown."""
    if pax_type == 3:
        b, tax = INFANT_FARE, 300
    else:
        b = base if pax_type == 1 else int(round(base * CHILD_FACTOR, -1))
        tax = _tax(b)
    return {"BaseFare": b, "Tax": tax, "PublishedFare": b + tax}


def _current_base(hit: dict[str, Any], key: str, sw_amount: int = 0) -> int:
    return hit["base"] + STATE.price_moves.get(key, 0) + sw_amount


def _key_of(hit: dict[str, Any]) -> str:
    t, dep = hit["template"], hit["dep"]
    return f"{t.airline}{t.number}@{dep.date().isoformat()}"


def _check_passengers(passengers: list[dict[str, Any]], pax: tuple[int, int, int]) -> str | None:
    if not passengers:
        return "Passengers are required"
    counts = [sum(1 for p in passengers if int(p.get("PaxType", 1)) == t) for t in (1, 2, 3)]
    if counts[0] + counts[1] > 9:
        return "At most 9 passengers (adults and children) per PNR"
    if tuple(counts) != tuple(pax):
        return f"Passenger count {tuple(counts)} does not match the search {tuple(pax)}"
    if sum(1 for p in passengers if p.get("IsLeadPax")) != 1:
        return "Exactly one passenger must be IsLeadPax"
    for p in passengers:
        if not p.get("FirstName") or not p.get("LastName") or not p.get("Title"):
            return "Every passenger needs Title, FirstName and LastName"
        if int(p.get("PaxType", 1)) in (2, 3) and not p.get("DateOfBirth"):
            return "Children and infants need DateOfBirth"
    return None


def _fare_moved(passengers: list[dict[str, Any]], base: int) -> bool:
    """True if any passenger carries a Fare that no longer matches the current fare."""
    for p in passengers:
        sent = p.get("Fare") or {}
        if "BaseFare" in sent:
            now = _pax_fare(base, int(p.get("PaxType", 1)))
            if int(sent["BaseFare"]) != now["BaseFare"] or int(sent.get("Tax", now["Tax"])) != now["Tax"]:
                return True
    return False


def _price_changed(hit: dict[str, Any], base: int, trace_id: str) -> dict[str, Any]:
    """Book/Ticket refused because the fare moved: nothing is booked, the new fare comes back."""
    t, dep, arr = hit["template"], hit["dep"], hit["arr"]
    r = _result("", t, dep, arr, base, *hit["pax"])
    return _ok({"PNR": None, "BookingId": 0, "IsPriceChanged": True, "IsTimeChanged": False,
                "SSRDenied": False, "SSRMessage": None,
                "FlightItinerary": {"Fare": r["Fare"], "FareBreakdown": r["FareBreakdown"]}}, trace_id)


def _new_booking(hit: dict[str, Any], trace_id: str, result_index: str, passengers: list[dict[str, Any]],
                 base: int, status: str) -> dict[str, Any]:
    t, dep, arr = hit["template"], hit["dep"], hit["arr"]
    key = _key_of(hit)
    r = _result(result_index, t, dep, arr, base, *hit["pax"])
    booking_id = STATE.next_id("air.booking", 1_400_001)
    pnr = STATE.code(f"pnr:{booking_id}")
    pax_out = []
    for n, p in enumerate(passengers, start=1):
        pax_out.append({
            "PaxId": booking_id * 10 + n, "Title": p.get("Title"), "FirstName": p.get("FirstName"),
            "LastName": p.get("LastName"), "PaxType": int(p.get("PaxType", 1)), "IsLeadPax": bool(p.get("IsLeadPax")),
            "DateOfBirth": p.get("DateOfBirth"), "Gender": p.get("Gender"),
            "Fare": _pax_fare(base, int(p.get("PaxType", 1))), "Ticket": None, "Cancelled": False,
        })
    booking = {
        "BookingId": booking_id, "PNR": pnr, "TraceId": trace_id, "ResultIndex": result_index, "FlightKey": key,
        "IsLCC": inv.AIRLINES[t.airline]["lcc"], "Source": r["Source"], "Origin": t.origin,
        "Destination": t.destination, "AirlineCode": t.airline, "Departure": dep, "Status": status,
        "AirlineCancelled": key in STATE.cancelled_flights, "LastTicketDate": r["LastTicketDate"],
        "Fare": r["Fare"], "FareBreakdown": r["FareBreakdown"], "Segments": r["Segments"],
        "Passengers": pax_out, "CreatedAt": STATE.now.isoformat(),
    }
    STATE.bookings[str(booking_id)] = booking
    STATE.seats_sold[key] = STATE.seats_sold.get(key, 0) + sum(1 for p in pax_out if p["PaxType"] != 3)
    return booking


def _issue_tickets(b: dict[str, Any]) -> None:
    for p in b["Passengers"]:
        if p["Ticket"] is None:
            tid = STATE.next_id("air.ticket", 7_000_001)
            p["Ticket"] = {"TicketId": tid, "TicketNumber": f"098-{5_100_000_000 + tid}",
                           "IssueDate": STATE.now.isoformat(), "Status": "OK"}
    b["Status"] = "Ticketed"
    b["TicketedAt"] = STATE.now.isoformat()


def _return_seats(b: dict[str, Any], passengers: list[dict[str, Any]]) -> None:
    n = sum(1 for p in passengers if p["PaxType"] != 3)
    STATE.seats_sold[b["FlightKey"]] = max(0, STATE.seats_sold.get(b["FlightKey"], 0) - n)


def itinerary(b: dict[str, Any]) -> dict[str, Any]:
    """FlightItinerary as GetBookingDetails, Book and Ticket return it."""
    return {
        "BookingId": b["BookingId"], "PNR": b["PNR"], "IsLCC": b["IsLCC"], "Source": b["Source"],
        "Origin": b["Origin"], "Destination": b["Destination"], "AirlineCode": b["AirlineCode"],
        "ValidatingAirlineCode": b["AirlineCode"], "LastTicketDate": b["LastTicketDate"],
        "Status": b["Status"], "IsAirlineCancelled": b["AirlineCancelled"], "Fare": b["Fare"],
        "FareBreakdown": b["FareBreakdown"], "Segments": b["Segments"],
        "Passenger": [{k: v for k, v in p.items()} for p in b["Passengers"]],
        "_FlightKey": b["FlightKey"],  # mock-only helper
    }


def tick() -> None:
    """Let the demo clock act: holds past LastTicketDate are released, due change requests complete."""
    for b in STATE.bookings.values():
        if b["Status"] == "Hold" and b["LastTicketDate"] and STATE.now > datetime.fromisoformat(b["LastTicketDate"]):
            b["Status"] = "Released"
            b["ReleasedReason"] = "Hold expired at LastTicketDate"
            _return_seats(b, b["Passengers"])
    for cr in STATE.change_requests.values():
        due = datetime.fromisoformat(cr["CreatedAt"]) + timedelta(minutes=CHANGE_REQUEST_MINUTES)
        if cr["ChangeRequestStatus"] == CR_UNASSIGNED and cr["RequestType"] != REQUEST_REISSUE and STATE.now >= due:
            cr["ChangeRequestStatus"] = CR_COMPLETED
            b = STATE.bookings[str(cr["BookingId"])]
            pax = next(p for p in b["Passengers"] if p["Ticket"] and p["Ticket"]["TicketId"] == cr["TicketId"])
            pax["Cancelled"] = True
            pax["Ticket"]["Status"] = "Cancelled"
            _return_seats(b, [pax])
            if all(p["Cancelled"] for p in b["Passengers"]):
                b["Status"] = "Cancelled"


def airline_cancel(key: str) -> list[int]:
    """/sim/cancel-flight: the airline cancels a flight. Held PNRs are released; ticketed PNRs stay ticketed
    and are flagged, so their change requests refund in full."""
    affected = []
    for b in STATE.bookings.values():
        if b["FlightKey"] == key and b["Status"] in ("Hold", "Ticketed"):
            b["AirlineCancelled"] = True
            for seg in b["Segments"][0]:
                seg["FlightStatus"] = "Cancelled"
            if b["Status"] == "Hold":
                b["Status"] = "Released"
                b["ReleasedReason"] = "Flight cancelled by the airline"
                _return_seats(b, b["Passengers"])
            affected.append(b["BookingId"])
    return affected


def _charges(b: dict[str, Any], passengers: list[dict[str, Any]]) -> tuple[int, int]:
    """(cancellation charge, refund) in INR for cancelling these passengers now."""
    paid = sum(p["Fare"]["PublishedFare"] for p in passengers)
    if b["AirlineCancelled"]:
        return 0, paid  # an airline cancellation refunds in full, whatever CancellationType says
    if STATE.now > b["Departure"] - timedelta(hours=CANCEL_CUTOFF_HOURS[b["IsLCC"]]):
        return paid, 0  # past the cut-off: treated as a no-show, nothing back
    charge = 0
    for p in passengers:
        charge += min(p["Fare"]["PublishedFare"], 0 if p["PaxType"] == 3 else CANCEL_CHARGE[b["IsLCC"]])
    return charge, paid - charge


def _find(body: dict[str, Any]) -> dict[str, Any] | None:
    if body.get("BookingId"):
        return STATE.bookings.get(str(int(body["BookingId"])))
    if body.get("PNR"):
        hits = [b for b in STATE.bookings.values() if b["PNR"] == body["PNR"]]
        return hits[-1] if hits else None
    if body.get("TraceId"):
        hits = [b for b in STATE.bookings.values() if b["TraceId"] == body["TraceId"]
                and (not body.get("ResultIndex") or b["ResultIndex"] == body["ResultIndex"])]
        return hits[-1] if hits else None
    return None


@router.post(f"{AIR}/Book")
def book(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Holds a full-service PNR. Rejects IsLCC results: TBO says Book 'will not work for LCC airline because
    LCC airline is ticketed directly'."""
    STATE.log_call("Air.Book", body)
    if err := token_error(body.get("TokenId")):
        return err
    tick()
    sw = write_switch("Air.Book")
    trace = STATE.get_trace(body.get("TraceId", ""))
    if trace is None:
        return air_error(5, "TraceId expired or not found. Search again.", body.get("TraceId"))
    hit = trace.results.get(body.get("ResultIndex", ""))
    if hit is None:
        return air_error(5, "ResultIndex not found for this TraceId.", trace.trace_id)
    if hit["result"]["IsLCC"]:
        return air_error(E_LCC_BOOK, "Book will not work for LCC airline because LCC airline is ticketed directly. "
                                     "Call Ticket with the passenger details.", trace.trace_id)
    passengers = body.get("Passengers") or []
    if msg := _check_passengers(passengers, hit["pax"]):
        return air_error(E_PASSENGERS, msg, trace.trace_id)
    key = _key_of(hit)
    if key in STATE.cancelled_flights:
        return air_error(E_FLIGHT_CANCELLED, "Flight is cancelled by the airline.", trace.trace_id)
    needed = hit["pax"][0] + hit["pax"][1]
    if (sw and sw.mode == "sold_out") or seats_left(key, hit["template"]) < needed:
        return air_error(E_SOLD_OUT, "Requested seats are no longer available.", trace.trace_id)
    base = _current_base(hit, key, sw.amount if sw and sw.mode == "price_move" else 0)
    if (sw and sw.mode == "price_move") or (base != hit["base"] and _fare_moved(passengers, base)):
        return _price_changed(hit, base, trace.trace_id)
    b = _new_booking(hit, trace.trace_id, body["ResultIndex"], passengers, base, "Hold")
    timeout_after_commit("Air.Book", sw)
    return _ok({"PNR": b["PNR"], "BookingId": b["BookingId"], "SSRDenied": False, "SSRMessage": None,
                "Status": 1, "IsPriceChanged": False, "IsTimeChanged": False,
                "FlightItinerary": itinerary(b)}, trace.trace_id)


@router.post(f"{AIR}/Ticket")
def ticket(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Two shapes, as in TBO:
    - full-service: TraceId, PNR, BookingId (optional IsPriceChangeAccepted) tickets a held PNR;
    - low-cost: TraceId, ResultIndex, Passengers books and tickets in one call.
    """
    STATE.log_call("Air.Ticket", body)
    if err := token_error(body.get("TokenId")):
        return err
    tick()
    sw = write_switch("Air.Ticket")
    if body.get("BookingId") or body.get("PNR"):
        return _ticket_held(body, sw)
    trace = STATE.get_trace(body.get("TraceId", ""))
    if trace is None:
        return air_error(5, "TraceId expired or not found. Search again.", body.get("TraceId"))
    hit = trace.results.get(body.get("ResultIndex", ""))
    if hit is None:
        return air_error(5, "ResultIndex not found for this TraceId.", trace.trace_id)
    if not hit["result"]["IsLCC"]:
        return air_error(E_STATE, "Non-LCC fares must be held with Book first, then ticketed by PNR and BookingId.",
                         trace.trace_id)
    passengers = body.get("Passengers") or []
    if msg := _check_passengers(passengers, hit["pax"]):
        return air_error(E_PASSENGERS, msg, trace.trace_id)
    key = _key_of(hit)
    if key in STATE.cancelled_flights:
        return air_error(E_FLIGHT_CANCELLED, "Flight is cancelled by the airline.", trace.trace_id)
    needed = hit["pax"][0] + hit["pax"][1]
    if (sw and sw.mode == "sold_out") or seats_left(key, hit["template"]) < needed:
        return air_error(E_SOLD_OUT, "Requested seats are no longer available.", trace.trace_id)
    moved_by_switch = bool(sw and sw.mode == "price_move")
    base = _current_base(hit, key, sw.amount if moved_by_switch else 0)
    if (moved_by_switch or base != hit["base"] and _fare_moved(passengers, base)) \
            and not body.get("IsPriceChangeAccepted"):
        return _price_changed(hit, base, trace.trace_id)
    b = _new_booking(hit, trace.trace_id, body["ResultIndex"], passengers, base, "Ticketed")
    _issue_tickets(b)
    timeout_after_commit("Air.Ticket", sw)
    return _ok({"PNR": b["PNR"], "BookingId": b["BookingId"], "SSRDenied": False, "SSRMessage": None,
                "IsPriceChanged": False, "IsTimeChanged": False, "TicketStatus": 1,
                "FlightItinerary": itinerary(b)}, trace.trace_id)


def _ticket_held(body: dict[str, Any], sw: Any) -> dict[str, Any]:
    b = _find({"BookingId": body.get("BookingId"), "PNR": body.get("PNR")})
    trace_id = body.get("TraceId")
    if b is None:
        return air_error(E_NOT_FOUND, "Booking not found.", trace_id)
    if b["IsLCC"]:
        return air_error(E_STATE, "LCC bookings are ticketed at booking time.", trace_id)
    if b["Status"] == "Ticketed":
        return air_error(E_STATE, "PNR is already ticketed.", trace_id)
    if b["Status"] != "Hold":
        reason = b.get("ReleasedReason", b["Status"])
        return air_error(E_STATE, f"PNR is not on hold ({reason}).", trace_id)
    if b["AirlineCancelled"]:
        return air_error(E_FLIGHT_CANCELLED, "Flight is cancelled by the airline.", trace_id)
    if sw and sw.mode == "sold_out":
        return air_error(E_SOLD_OUT, "Fare class closed; the airline would not ticket this PNR.", trace_id)
    if sw and sw.mode == "price_move":
        # The airline re-prices the held fare at ticketing: the adult base moves by the switch amount.
        adult = next((p for p in b["Passengers"] if p["PaxType"] == 1), b["Passengers"][0])
        new_base = adult["Fare"]["BaseFare"] + sw.amount
        new_fares = [_pax_fare(new_base, p["PaxType"]) for p in b["Passengers"]]
        published = sum(f["PublishedFare"] for f in new_fares)
        if not body.get("IsPriceChangeAccepted"):
            fare = {**b["Fare"], "PublishedFare": published}
            return _ok({"PNR": b["PNR"], "BookingId": b["BookingId"], "IsPriceChanged": True,
                        "IsTimeChanged": False, "SSRDenied": False, "SSRMessage": None,
                        "FlightItinerary": {**itinerary(b), "Fare": fare}}, trace_id)
        for p, f in zip(b["Passengers"], new_fares, strict=True):
            p["Fare"] = f
        b["Fare"] = {**b["Fare"], "PublishedFare": published}
    _issue_tickets(b)
    timeout_after_commit("Air.Ticket", sw)
    return _ok({"PNR": b["PNR"], "BookingId": b["BookingId"], "SSRDenied": False, "SSRMessage": None,
                "IsPriceChanged": False, "IsTimeChanged": False, "TicketStatus": 1,
                "FlightItinerary": itinerary(b)}, trace_id)


@router.post(f"{AIR}/GetBookingDetails")
def get_booking_details(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Look a booking up by BookingId, by PNR, or by TraceId (plus ResultIndex): the last one is how we
    reconcile a Ticket that timed out before we learned its BookingId."""
    STATE.log_call("Air.GetBookingDetails", body)
    if err := token_error(body.get("TokenId")):
        return err
    tick()
    maybe_fail("Air.GetBookingDetails")
    b = _find(body)
    if b is None:
        return air_error(E_NOT_FOUND, "No booking found for the given details.", body.get("TraceId"))
    return {"Response": {"ResponseStatus": 1, "Error": {"ErrorCode": 0, "ErrorMessage": ""},
                         "TraceId": b["TraceId"], "FlightItinerary": itinerary(b)}}


@router.post(f"{AIR}/ReleasePNRRequest")
def release_pnr(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Releases a held (not ticketed) full-service PNR at no charge."""
    STATE.log_call("Air.ReleasePNRRequest", body)
    if err := token_error(body.get("TokenId")):
        return err
    tick()
    sw = write_switch("Air.ReleasePNRRequest")
    b = _find({"BookingId": body.get("BookingId")})
    if b is None:
        return air_error(E_NOT_FOUND, "Booking not found.")
    if b["Status"] == "Ticketed":
        return air_error(E_STATE, "Ticketed PNRs cannot be released. Send a change request to cancel.")
    if b["Status"] == "Hold":
        b["Status"] = "Released"
        b["ReleasedReason"] = "Released by the agent"
        _return_seats(b, b["Passengers"])
    timeout_after_commit("Air.ReleasePNRRequest", sw)
    return {"Response": {"ResponseStatus": 1, "Error": {"ErrorCode": 0, "ErrorMessage": ""},
                         "BookingId": b["BookingId"], "PNR": b["PNR"], "Status": b["Status"]}}


def _target_passengers(b: dict[str, Any], body: dict[str, Any]) -> list[dict[str, Any]]:
    live = [p for p in b["Passengers"] if p["Ticket"] and not p["Cancelled"]]
    rtype = int(body.get("RequestType", REQUEST_FULL_CANCEL))
    if rtype == REQUEST_FULL_CANCEL or (rtype == REQUEST_REISSUE and not body.get("TicketId")):
        return live
    wanted = {int(t) for t in body.get("TicketId") or []}
    return [p for p in live if p["Ticket"]["TicketId"] in wanted]


@router.post(f"{AIR}/GetCancellationCharges")
def get_cancellation_charges(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    STATE.log_call("Air.GetCancellationCharges", body)
    if err := token_error(body.get("TokenId")):
        return err
    tick()
    maybe_fail("Air.GetCancellationCharges")
    b = _find({"BookingId": body.get("BookingId")})
    if b is None:
        return air_error(E_NOT_FOUND, "Booking not found.")
    if b["Status"] != "Ticketed":
        return air_error(E_STATE, f"Booking is {b['Status']}; only ticketed bookings have cancellation charges.")
    pax = _target_passengers(b, body)
    charge, refund = _charges(b, pax)
    return {"Response": {"ResponseStatus": 1, "Error": {"ErrorCode": 0, "ErrorMessage": ""},
                         "RefundAmount": refund, "CancellationCharge": charge, "Currency": "INR",
                         "Remarks": "Airline cancelled the flight: full refund" if b["AirlineCancelled"]
                         else "As per fare rules"}}


@router.post(f"{AIR}/SendChangeRequest")
def send_change_request(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """RequestType 1 full cancellation, 2 partial (by TicketId), 3 reissuance. One change request per ticket.
    Cancellations complete after the airline desk works them; a reissuance stays with the desk."""
    STATE.log_call("Air.SendChangeRequest", body)
    if err := token_error(body.get("TokenId")):
        return err
    tick()
    sw = write_switch("Air.SendChangeRequest")
    b = _find({"BookingId": body.get("BookingId")})
    if b is None:
        return air_error(E_NOT_FOUND, "Booking not found.")
    if b["Status"] != "Ticketed":
        return air_error(E_CHANGE_REQUEST, f"Booking is {b['Status']}; change requests need a ticketed booking.")
    rtype = int(body.get("RequestType", REQUEST_FULL_CANCEL))
    if rtype not in (REQUEST_FULL_CANCEL, REQUEST_PARTIAL_CANCEL, REQUEST_REISSUE):
        return air_error(E_CHANGE_REQUEST, "RequestType must be 1, 2 or 3.")
    pax = _target_passengers(b, body)
    if not pax:
        return air_error(E_CHANGE_REQUEST, "No live tickets match this request.")
    open_ids = {cr["TicketId"] for cr in STATE.change_requests.values()
                if cr["BookingId"] == b["BookingId"] and cr["ChangeRequestStatus"] in (CR_UNASSIGNED, CR_ACKNOWLEDGED)}
    if any(p["Ticket"]["TicketId"] in open_ids for p in pax):
        return air_error(E_CHANGE_REQUEST, "A change request is already open for one of these tickets.")
    cancel_type = int(body.get("CancellationType", 0))
    info = []
    for p in pax:
        charge, refund = _charges(b, [p])
        cr_id = STATE.next_id("air.cr", 90_001)
        cr = {"ChangeRequestId": cr_id, "BookingId": b["BookingId"], "TicketId": p["Ticket"]["TicketId"],
              "RequestType": rtype, "CancellationType": cancel_type, "Remarks": body.get("Remarks", ""),
              "ChangeRequestStatus": CR_ACKNOWLEDGED if rtype == REQUEST_REISSUE else CR_UNASSIGNED,
              "CancellationCharge": 0 if rtype == REQUEST_REISSUE else charge,
              "RefundedAmount": 0 if rtype == REQUEST_REISSUE else refund,
              "CreatedAt": STATE.now.isoformat()}
        STATE.change_requests[str(cr_id)] = cr
        info.append({"ChangeRequestId": cr_id, "TicketId": cr["TicketId"], "Status": 1, "Remarks": cr["Remarks"],
                     "ChangeRequestStatus": cr["ChangeRequestStatus"]})
    timeout_after_commit("Air.SendChangeRequest", sw)
    return {"Response": {"ResponseStatus": 1, "Error": {"ErrorCode": 0, "ErrorMessage": ""},
                         "B2B2BStatus": False, "TicketCRInfo": info}}


@router.post(f"{AIR}/GetChangeRequestStatus")
def get_change_request_status(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """ChangeRequestStatus: 0 NotSet, 1 Unassigned, 2 Assigned, 3 Acknowledged, 4 Completed, 5 Rejected,
    6 Closed, 7 Pending, 8 Other. Amounts show once the request is Completed."""
    STATE.log_call("Air.GetChangeRequestStatus", body)
    if err := token_error(body.get("TokenId")):
        return err
    tick()
    maybe_fail("Air.GetChangeRequestStatus")
    cr = STATE.change_requests.get(str(body.get("ChangeRequestId", "")))
    if cr is None:
        return air_error(E_NOT_FOUND, "Change request not found.")
    done = cr["ChangeRequestStatus"] == CR_COMPLETED
    return {"Response": {"ResponseStatus": 1, "Error": {"ErrorCode": 0, "ErrorMessage": ""},
                         "ChangeRequestId": cr["ChangeRequestId"], "ChangeRequestStatus": cr["ChangeRequestStatus"],
                         "RefundedAmount": cr["RefundedAmount"] if done else 0,
                         "CancellationCharge": cr["CancellationCharge"] if done else 0,
                         "ServiceTaxOnRAF": 0, "TicketId": cr["TicketId"], "BookingId": cr["BookingId"]}}
