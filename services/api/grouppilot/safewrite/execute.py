"""Execute an approved change. BUILDER 1 OWNS THIS FILE.

The contract (see docs/workstreams/builder-1-safe-write.md):
- verify the token (token.verify) and the kill switch before anything runs;
- create one ExecutionStep per op with idempotency_key = sha256(change_id:seq:op); a step already done is skipped;
- run ops in seq order through the TBO adapter; re-price on hotel.prebook and air.farequote and void the
  approval (status "voided") if the price moved, so the agent re-approves;
- on a timeout from Book or Ticket, call GetBookingDetails / BookingDetail before any retry (TBO has no
  idempotency keys), at most policy execution.max_attempts;
- if a step fails, run the compensation op of every done reversible step in reverse order (status
  "rolled_back"), then post ledger lines only for what really happened;
- bump the trip version when the change is done.

How a step runs (`_run_step`):
1. Before calling TBO, the step saves what it is about to send (search TraceId, ResultIndex, our reference) so a
   lookup can find the booking even if we never hear back.
2. An answer that is certain (booked, sold out, price changed, refused) settles the step at once.
3. An answer that is not certain (timeout, 5xx) means "maybe booked": look the booking up first. Found: the
   step is done. Not found: try again, at most `execution.max_attempts` calls in all.

Letting go of old bookings (`LET_GO`, in a change that moves or cancels a trip) works differently. Those steps run
last, after everything new is secured. If TBO refuses one, undoing the new trip would leave the group with neither,
so the step is marked failed, listed for the agent to finish by hand, and the rest carries on.

End states: "done" (everything ran, `needs_attention` lists any old booking TBO wouldn't cancel), "voided" (a price moved: nothing kept, re-approve), "rolled_back" (a step
failed and every done step was undone), "failed" (a step failed and something could not be undone: a ticket
already issued, or a compensation that itself failed; the result lists what needs the agent).
"""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from ..adapters.tbo import TboError, TboTimeout, get_tbo
from ..contracts.change import ChangeDiff, Op
from ..core import audit
from ..core import models as m
from ..core.policy import get_policy
from . import token as tokens
from .preview import load_diff

TERMINAL = ("done", "voided", "rolled_back", "failed")
sleep: Callable[[float], None] = time.sleep  # tests replace this so backoff costs nothing


class ExecutionBlocked(RuntimeError):
    pass


class PriceMoved(Exception):
    def __init__(self, what: str, expected_paise: int, now_paise: int) -> None:
        super().__init__(f"{what}: price moved from {expected_paise} to {now_paise} paise")
        self.what, self.expected_paise, self.now_paise = what, expected_paise, now_paise


class StepFailed(Exception):
    """A definite failure: TBO said no, nothing was booked by this call."""


class OutcomeUnknown(Exception):
    """Timeout or server error on a write: the booking may or may not exist."""


def idempotency_key(change_id: str, seq: int, op: str) -> str:
    return hashlib.sha256(f"{change_id}:{seq}:{op}".encode()).hexdigest()


def reference_for(step: m.ExecutionStep) -> str:
    """Our own reference sent with every booking, so BookingDetail can find it after a timeout."""
    return f"GP-{step.idempotency_key[:20]}"


def _paise(x: Any) -> int:
    return int(round(float(x) * 100))


# ---------------------------------------------------------------------------------------------------------
# Talking to TBO: classify adapter errors
# ---------------------------------------------------------------------------------------------------------

def call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Call the adapter and sort its failures into: outcome unknown, price moved, or a definite no."""
    try:
        return fn(*args, **kwargs)
    except TboTimeout as e:
        raise OutcomeUnknown(str(e)) from e
    except httpx.TimeoutException as e:  # belt and braces: the adapter already maps these to TboTimeout
        raise OutcomeUnknown(str(e)) from e
    except TboError as e:
        if e.code is not None and e.code >= 500:
            raise OutcomeUnknown(str(e)) from e
        if e.code == 409:
            raise PriceMoved(e.method, 0, _paise((e.raw or {}).get("TotalFare", 0))) from e
        raise StepFailed(str(e)) from e


# ---------------------------------------------------------------------------------------------------------
# Context shared by the steps of one execution
# ---------------------------------------------------------------------------------------------------------

@dataclass
class Ctx:
    s: Session
    diff: ChangeDiff
    trip: m.Trip
    steps: dict[int, m.ExecutionStep]
    actor: str
    penalties: list[dict[str, Any]] = field(default_factory=list)
    needs_attention: list[str] = field(default_factory=list)

    def option(self, option_id: str) -> dict[str, Any]:
        row = self.s.query(m.SearchOption).filter_by(trip_id=self.diff.trip_id, option_id=option_id).one()
        return row.data

    def travellers(self, ids: list[str]) -> list[m.Traveller]:
        rows = {t.id: t for t in self.s.query(m.Traveller).filter(m.Traveller.id.in_(ids))}
        return [rows[i] for i in ids if i in rows]

    def quote_travellers(self, option_id: str) -> list[str]:
        quote_id = next((o.params.get("quote_id") for o in self.diff.ops if o.params.get("quote_id")), None)
        q = self.s.get(m.Quote, quote_id) if quote_id else None
        if q is None:
            return []
        out: list[str] = []
        for ln in q.data["lines"]:
            if ln["option_id"] == option_id:
                out += [t for t in ln["travellers"] if t not in out]
        return out

    def done_result(self, op_name: str, **match: Any) -> dict[str, Any] | None:
        for st in sorted(self.steps.values(), key=lambda x: x.seq):
            op = self.diff.ops[st.seq - 1]
            if st.op == op_name and st.status == "done" and all(op.params.get(k) == v for k, v in match.items()):
                return st.result
        return None

    def save(self, step: m.ExecutionStep, **result: Any) -> None:
        step.result = {**(step.result or {}), **result}
        self.s.commit()


PAX_TYPE = {"adult": 1, "child": 2, "infant": 3}
TITLE = {1: "Mr", 2: "Mstr", 3: "Mstr"}


def _split_name(full: str) -> tuple[str, str]:
    parts = full.strip().split()
    return (" ".join(parts[:-1]) or parts[0], parts[-1]) if parts else ("Guest", "Guest")


def _passengers(people: list[m.Traveller], fare_by_type: dict[int, dict[str, int]]) -> list[dict[str, Any]]:
    out = []
    for i, t in enumerate(people):
        first, last = _split_name(t.data.get("full_name", "Guest"))
        ptype = PAX_TYPE.get(t.data.get("pax_type", "adult"), 1)
        dob = t.data.get("date_of_birth")
        if ptype in (2, 3) and not dob:
            raise StepFailed(f"{t.data.get('full_name')} is a {t.data.get('pax_type')} and needs a date of birth "
                             "before the airline will ticket")
        p = {"Title": t.data.get("title") or TITLE[ptype], "FirstName": first, "LastName": last, "PaxType": ptype,
             "Gender": 1, "IsLeadPax": i == 0, "DateOfBirth": dob,
             "ContactNo": t.data.get("phone") or "", "Email": t.data.get("email") or "",
             "AddressLine1": "", "City": "", "CountryCode": "IN", "Nationality": "IN"}
        if ptype in fare_by_type:
            p["Fare"] = fare_by_type[ptype]
        out.append(p)
    return out


def _counts(people: list[m.Traveller]) -> tuple[int, int, int]:
    kinds = [t.data.get("pax_type", "adult") for t in people]
    return kinds.count("adult"), kinds.count("child"), kinds.count("infant")


def _find_flight(resp: dict[str, Any], opt: dict[str, Any]) -> dict[str, Any] | None:
    key = (opt.get("ref") or {}).get("raw", {}).get("flight_key")
    code, number = opt["flight_number"].split()
    for r in (resp.get("Results") or [[]])[0]:
        seg = r["Segments"][0][0]
        if key and r.get("_FlightKey") == key:
            return r
        if seg["Airline"]["AirlineCode"] == code and str(seg["Airline"]["FlightNumber"]) == number:
            return r
    return None


def _fare_by_type(r: dict[str, Any]) -> dict[int, dict[str, int]]:
    out = {}
    for fb in r.get("FareBreakdown") or []:
        n = max(1, int(fb["PassengerCount"]))
        out[int(fb["PassengerType"])] = {"BaseFare": int(fb["BaseFare"]) // n, "Tax": int(fb["Tax"]) // n}
    return out


def _search_for(ctx: Ctx, opt: dict[str, Any], people: list[m.Traveller]) -> tuple[dict[str, Any], dict[str, Any]]:
    """A fresh Search for exactly this PNR's passengers (a TraceId lasts 15 minutes and is tied to pax counts)."""
    adults, children, infants = _counts(people)
    day = datetime.fromisoformat(str(opt["departs_at"])).date()
    resp = call(get_tbo().air_search, opt["origin"], opt["destination"], day, adults, children, infants)
    r = _find_flight(resp, opt)
    if r is None:
        raise StepFailed(f"{opt['flight_number']} is no longer sold for {len(people)} seats")
    return resp, r


def _air_resp_inner(resp: dict[str, Any]) -> dict[str, Any]:
    return resp.get("Response", resp)


# ---------------------------------------------------------------------------------------------------------
# Op handlers: run, look up after an unknown outcome, compensate
# ---------------------------------------------------------------------------------------------------------

def _hotel_prebook(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    opt = ctx.option(op.params["option_id"])
    data = call(get_tbo().hotel_prebook, opt["ref"]["booking_code"])
    rooms = (data.get("HotelResult") or [{}])[0].get("Rooms") or []
    if data.get("Status", {}).get("Code") != 200 or not rooms:
        raise StepFailed(f"{opt['hotel_name']}: {data.get('Status', {}).get('Description', 'not available')}")
    now = _paise(rooms[0]["TotalFare"])
    if now != op.expected_paise and get_policy().get("approvals.void_on_price_move", True):
        raise PriceMoved(f"{opt['hotel_name']} at PreBook", op.expected_paise, now)
    return {"total_paise": now, "total_fare": rooms[0]["TotalFare"]}


def _hotel_customers(ctx: Ctx, opt: dict[str, Any]) -> list[dict[str, Any]]:
    people = ctx.travellers(ctx.quote_travellers(opt["option_id"])) or []
    rooms = int(opt["rooms"])
    per_room = max(1, math.ceil(len(people) / rooms)) if people else 1
    out = []
    for i in range(rooms):
        group = people[i * per_room:(i + 1) * per_room] or people[:1]
        names = []
        for t in group:
            first, last = _split_name(t.data.get("full_name", "Guest"))
            names.append({"Title": "Mr", "FirstName": first, "LastName": last,
                          "Type": "Child" if t.data.get("pax_type") == "child" else "Adult"})
        out.append({"CustomerNames": names or [{"Title": "Mr", "FirstName": "Guest", "LastName": "Guest",
                                                 "Type": "Adult"}]})
    return out


def _hotel_book(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    opt = ctx.option(op.params["option_id"])
    pre = ctx.done_result("hotel.prebook", option_id=op.params["option_id"]) or {}
    ref = reference_for(step)
    ctx.save(step, reference=ref)
    data = call(get_tbo().hotel_book, opt["ref"]["booking_code"], _hotel_customers(ctx, opt), ref,
                pre.get("total_fare", opt["total_paise"] / 100), "", "")
    if data.get("IsPriceChanged"):
        raise PriceMoved(f"{opt['hotel_name']} at Book", op.expected_paise, _paise(data.get("TotalFare", 0)))
    return _hotel_booked(ctx, op, opt, data["ConfirmationNumber"], _paise(data["TotalFare"]), ref)


def _hotel_booked(ctx: Ctx, op: Op, opt: dict[str, Any], conf: str, amount: int, ref: str) -> dict[str, Any]:
    bid = f"bk_{conf}"
    if ctx.s.get(m.Booking, bid) is None:
        ctx.s.add(m.Booking(id=bid, trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id, product="hotel",
                            status="confirmed", amount_paise=amount,
                            cancel_by=datetime.fromisoformat(opt["cancel_by"]) if opt.get("cancel_by") else None,
                            data={"confirmation": conf, "reference": ref, "option_id": op.params["option_id"],
                                  "hotel": opt["hotel_name"], "rooms": opt["rooms"]}))
    return {"confirmation": conf, "booking_id": bid, "amount_paise": amount, "reference": ref}


def _hotel_book_lookup(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any] | None:
    ref = (step.result or {}).get("reference")
    if not ref:
        return None
    d = call(get_tbo().hotel_booking_detail, reference_id=ref)
    if not d:
        return None
    det = d.get("BookingDetail", d)
    if det.get("BookingStatus") != "Confirmed":
        return None
    return _hotel_booked(ctx, op, ctx.option(op.params["option_id"]), det["ConfirmationNumber"],
                         _paise(det["TotalFare"]), ref)


def _hotel_cancel(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    conf = step.result["confirmation"]
    data = call(get_tbo().hotel_cancel, conf)
    charge = _paise(data.get("CancellationCharge") or 0)
    b = ctx.s.get(m.Booking, step.result["booking_id"])
    if b:
        b.status = "cancelled"
    if charge:
        ctx.penalties.append({"booking_id": step.result["booking_id"], "amount_paise": charge,
                              "description": f"Cancellation charge on {conf} during rollback"})
    return {"cancelled": conf, "charge_paise": charge}


def _air_farequote(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    opt = ctx.option(op.params["option_id"])
    sample = int((opt.get("ref") or {}).get("raw", {}).get("searched_pax") or min(op.params.get("pax", 1), 9))
    day = datetime.fromisoformat(str(opt["departs_at"])).date()
    resp = call(get_tbo().air_search, opt["origin"], opt["destination"], day, sample)
    r = _find_flight(resp, opt)
    if r is None:
        raise StepFailed(f"{opt['flight_number']} is no longer on sale")
    fq = call(get_tbo().fare_quote, resp["TraceId"], r["ResultIndex"])
    res = fq.get("Results", fq)
    per_pax = _paise(res["Fare"]["PublishedFare"]) // sample
    if per_pax != int(opt["per_pax_paise"]) and get_policy().get("approvals.void_on_price_move", True):
        raise PriceMoved(f"{opt['flight_number']} at FareQuote", int(opt["per_pax_paise"]), per_pax)
    return {"per_pax_paise": per_pax}


def _air_booked(ctx: Ctx, op: Op, opt: dict[str, Any], it: dict[str, Any], status: str) -> dict[str, Any]:
    bid = f"bk_air_{it['BookingId']}"
    amount = sum(_paise(p["Fare"]["PublishedFare"]) for p in it.get("Passenger", []) if p.get("Fare"))
    b = ctx.s.get(m.Booking, bid)
    if b is None:
        ctx.s.add(m.Booking(id=bid, trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id, product="air",
                            status=status, amount_paise=amount,
                            data={"pnr": it["PNR"], "booking_id": it["BookingId"], "option_id": op.params["option_id"],
                                  "flight": opt["flight_number"], "travellers": op.params.get("travellers", []),
                                  "pnr_no": op.params.get("pnr")}))
    else:
        b.status, b.amount_paise = status, amount
    return {"pnr": it["PNR"], "tbo_booking_id": it["BookingId"], "booking_id": bid, "amount_paise": amount}


def _air_hold(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    opt = ctx.option(op.params["option_id"])
    people = ctx.travellers(op.params["travellers"])
    resp, r = _search_for(ctx, opt, people)
    ctx.save(step, trace_id=resp["TraceId"], result_index=r["ResultIndex"])
    out = _air_resp_inner(call(get_tbo().air_book, resp["TraceId"], r["ResultIndex"],
                               _passengers(people, _fare_by_type(r))))
    if out.get("IsPriceChanged"):
        new = _paise(out["FlightItinerary"]["Fare"]["PublishedFare"])
        raise PriceMoved(f"{opt['flight_number']} at Book", _paise(r["Fare"]["PublishedFare"]), new)
    return _air_booked(ctx, op, opt, out["FlightItinerary"], "held")


def _air_lookup_by_trace(ctx: Ctx, op: Op, step: m.ExecutionStep, want: str) -> dict[str, Any] | None:
    res = step.result or {}
    if not res.get("trace_id"):
        return None
    d = call(get_tbo().air_booking_details, trace_id=res["trace_id"], result_index=res.get("result_index"))
    if not d:
        return None
    it = d.get("FlightItinerary", d)
    if it.get("Status") not in want.split("|"):
        return None
    return _air_booked(ctx, op, ctx.option(op.params["option_id"]), it,
                       "ticketed" if it["Status"] == "Ticketed" else "held")


def _air_hold_lookup(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any] | None:
    return _air_lookup_by_trace(ctx, op, step, "Hold")


def _air_release(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    call(get_tbo().air_release_pnr, step.result["tbo_booking_id"], 4)
    b = ctx.s.get(m.Booking, step.result["booking_id"])
    if b:
        b.status = "cancelled"
    return {"released": step.result["pnr"]}


def _air_ticket(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    opt = ctx.option(op.params["option_id"])
    if not opt["is_lcc"]:
        held = ctx.done_result("air.hold", option_id=op.params["option_id"], pnr=op.params.get("pnr"))
        if not held:
            raise StepFailed(f"No held PNR to ticket for {opt['flight_number']}")
        ctx.save(step, held_booking_id=held["tbo_booking_id"], pnr=held["pnr"])
        out = _air_resp_inner(call(get_tbo().air_ticket_held, held.get("trace_id", ""), held["pnr"],
                                   held["tbo_booking_id"]))
        if out.get("IsPriceChanged"):
            raise PriceMoved(f"{opt['flight_number']} at Ticket", held["amount_paise"],
                             _paise(out["FlightItinerary"]["Fare"]["PublishedFare"]))
        return _air_booked(ctx, op, opt, out["FlightItinerary"], "ticketed")
    people = ctx.travellers(op.params["travellers"])
    resp, r = _search_for(ctx, opt, people)
    ctx.save(step, trace_id=resp["TraceId"], result_index=r["ResultIndex"])
    out = _air_resp_inner(call(get_tbo().air_ticket_lcc, resp["TraceId"], r["ResultIndex"],
                               _passengers(people, _fare_by_type(r))))
    if out.get("IsPriceChanged"):
        raise PriceMoved(f"{opt['flight_number']} at Ticket", _paise(r["Fare"]["PublishedFare"]),
                         _paise(out["FlightItinerary"]["Fare"]["PublishedFare"]))
    return _air_booked(ctx, op, opt, out["FlightItinerary"], "ticketed")


def _air_ticket_lookup(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any] | None:
    res = step.result or {}
    if res.get("held_booking_id"):
        d = call(get_tbo().air_booking_details, booking_id=res["held_booking_id"])
        it = (d or {}).get("FlightItinerary", d or {})
        if it.get("Status") != "Ticketed":
            return None
        return _air_booked(ctx, op, ctx.option(op.params["option_id"]), it, "ticketed")
    return _air_lookup_by_trace(ctx, op, step, "Ticketed")


def _air_change_request(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    """Ask the airline desk to cancel or reissue tickets (SendChangeRequest). By default a full cancellation of a PNR
    whose flight the airline cancelled: a refund with no charge. TBO works these offline, so a cancelled booking
    becomes pending_airline until GetChangeRequestStatus says Completed. With `keep_status` (some tickets of a PNR
    cancelled, or a name reissued) the PNR itself stays live."""
    p = op.params
    try:
        out = _air_resp_inner(call(get_tbo().air_send_change_request, p["tbo_booking_id"], int(p.get("request_type", 1)),
                                   int(p.get("cancellation_type", 2)), p.get("ticket_ids"),
                                   p.get("remarks", "Flight cancelled by the airline: full refund")))
        crs = [x["ChangeRequestId"] for x in out.get("TicketCRInfo") or []]
    except StepFailed as e:
        if "already open" not in str(e) or step.attempts < 2:
            raise  # refused, or someone else's request is open on this ticket: the agent has to look
        crs = []  # our earlier call got through before a timeout: the request is already with the airline
    b = ctx.s.get(m.Booking, p["booking_id"])
    if b:
        if not p.get("keep_status"):
            b.status = "pending_airline"
        b.data = {**b.data, "change_requests": (b.data.get("change_requests") or []) + crs}
    return {"change_requests": crs, "pnr": p.get("pnr")}


def _transfer_book(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    opt = ctx.option(op.params["option_id"])
    people = ctx.travellers(ctx.quote_travellers(op.params["option_id"]))
    lead = people[0].data.get("full_name", "Guest Guest") if people else "Guest Guest"
    first, last = _split_name(lead)
    ref = reference_for(step)
    ctx.save(step, reference=ref)
    day = date.fromisoformat(str(opt.get("service_date") or ctx.trip.data.get("start_date"))[:10])
    pax = len(people) or int(opt["max_pax"])
    # Re-price with a fresh search before booking, matching the supplier code the quote kept.
    code = ((opt.get("ref") or {}).get("raw") or {}).get("transfer_code")
    found = call(get_tbo().transfer_search, ctx.trip.data.get("destination_city_code", ""), day, pax)
    match = next((r for r in found.get("TransferResult") or []
                  if (r.get("TransferCode") == code if code else r["Vehicle"] == opt["vehicle"])), None)
    if match is None:
        raise StepFailed(f"{opt['vehicle']} is no longer offered on {day:%d %b}")
    if _paise(match["Price"]["TotalFare"]) != int(opt["total_paise"]) and get_policy().get(
            "approvals.void_on_price_move", True):
        raise PriceMoved(f"{opt['vehicle']} transfer", int(opt["total_paise"]), _paise(match["Price"]["TotalFare"]))
    # Pickup time is left to the supplier's default until the quote carries the arriving flight's time.
    data = call(get_tbo().transfer_book, match["TransferCode"], day, None, pax,
                {"FirstName": first, "LastName": last}, ref, match["Price"]["TotalFare"])
    return _transfer_booked(ctx, op, opt, data, ref)


def _transfer_booked(ctx: Ctx, op: Op, opt: dict[str, Any], data: dict[str, Any], ref: str) -> dict[str, Any]:
    bid = f"bk_{data['BookingId']}"
    if ctx.s.get(m.Booking, bid) is None:
        ctx.s.add(m.Booking(id=bid, trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id, product="transfer",
                            status="confirmed", amount_paise=_paise(data["TotalFare"]),
                            data={"supplier_id": data["BookingId"], "reference": ref,
                                  "option_id": op.params["option_id"], "vehicle": opt["vehicle"]}))
    return {"supplier_id": data["BookingId"], "booking_id": bid, "amount_paise": _paise(data["TotalFare"]),
            "reference": ref}


def _transfer_lookup(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any] | None:
    ref = (step.result or {}).get("reference")
    if not ref:
        return None
    d = call(get_tbo().transfer_booking_detail, reference_id=ref)
    if not d:
        return None
    det = d.get("BookingDetail", d)
    if det.get("BookingStatus") != "Confirmed":
        return None
    return _transfer_booked(ctx, op, ctx.option(op.params["option_id"]), det, ref)


def _transfer_cancel(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    data = call(get_tbo().transfer_cancel, step.result["supplier_id"])
    charge = _paise(data.get("CancellationCharge") or 0)
    b = ctx.s.get(m.Booking, step.result["booking_id"])
    if b:
        b.status = "cancelled"
    if charge:
        ctx.penalties.append({"booking_id": step.result["booking_id"], "amount_paise": charge,
                              "description": f"Cancellation charge on transfer {step.result['supplier_id']}"})
    return {"cancelled": step.result["supplier_id"], "charge_paise": charge}


def _experience_booked(ctx: Ctx, op: Op, data: dict[str, Any], ref: str) -> dict[str, Any]:
    bid = f"bk_{data['BookingId']}"
    if ctx.s.get(m.Booking, bid) is None:
        ctx.s.add(m.Booking(id=bid, trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id, product="experience",
                            status="confirmed", amount_paise=_paise(data["TotalFare"]),
                            data={"supplier_id": data["BookingId"], "reference": ref, "name": data["Name"],
                                  "option_id": op.params["option_id"], "code": data["ExperienceCode"],
                                  "people": op.params["travellers"]}))
    return {"supplier_id": data["BookingId"], "booking_id": bid, "amount_paise": _paise(data["TotalFare"]),
            "reference": ref}


def _experience_book(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    opt, ref, n = ctx.option(op.params["option_id"]), reference_for(step), len(op.params["travellers"])
    ctx.save(step, reference=ref)
    data = call(get_tbo().experience_book, opt["ref"]["raw"]["experience_code"],
                date.fromisoformat(str(opt["service_date"])[:10]), n, ref, opt["per_pax_paise"] * n / 100)
    return _experience_booked(ctx, op, data, ref)


def _experience_lookup(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any] | None:
    ref = (step.result or {}).get("reference")
    det = ((call(get_tbo().experience_booking_detail, ref) if ref else None) or {}).get("BookingDetail") or {}
    return _experience_booked(ctx, op, det, ref) if det.get("BookingStatus") == "Confirmed" else None


def _experience_undo(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    data = call(get_tbo().experience_cancel, step.result["supplier_id"])
    b = ctx.s.get(m.Booking, step.result["booking_id"])
    if b:
        b.status = "cancelled"
    return {"cancelled": step.result["supplier_id"], "charge_paise": _paise(data.get("CancellationCharge") or 0)}


def _experience_cancel_booking(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    return _cancel_booking(ctx, op, "experience", get_tbo().experience_cancel, op.params["supplier_id"])


def _experience_cancel_lookup(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any] | None:
    b = ctx.s.get(m.Booking, op.params["booking_id"])
    d = call(get_tbo().experience_booking_detail, b.data.get("reference")) if b else None
    return _cancelled_lookup(ctx, op, "experience", d, op.params["supplier_id"])


def _cancel_booking(ctx: Ctx, op: Op, kind: str, fn: Callable[[str], dict[str, Any]], ref: str) -> dict[str, Any]:
    """Cancel a booking made by an earlier change (moving the trip). TBO charges by the policy in force today."""
    data = call(fn, ref)
    charge = _paise(data.get("CancellationCharge") or 0)
    b = ctx.s.get(m.Booking, op.params["booking_id"])
    if b:
        b.status = "cancelled"
    return {"cancelled": ref, "product": kind, "charge_paise": charge,
            "refund_paise": _paise(data.get("RefundAmount") or 0)}


def _cancelled_lookup(ctx: Ctx, op: Op, kind: str, detail: dict[str, Any] | None, ref: str) -> dict[str, Any] | None:
    """After a timeout: did our cancel get through? Cancelling twice is an error at TBO, so look first."""
    det = (detail or {}).get("BookingDetail", detail or {})
    if det.get("BookingStatus") != "Cancelled":
        return None
    b = ctx.s.get(m.Booking, op.params["booking_id"])
    if b:
        b.status = "cancelled"
    return {"cancelled": ref, "product": kind, "charge_paise": _paise(det.get("CancellationCharge") or 0),
            "refund_paise": _paise(det.get("RefundAmount") or 0)}


def _hotel_cancel_lookup(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any] | None:
    b = ctx.s.get(m.Booking, op.params["booking_id"])
    d = call(get_tbo().hotel_booking_detail, reference_id=b.data.get("reference")) if b else None
    return _cancelled_lookup(ctx, op, "hotel", d, op.params["confirmation"])


def _transfer_cancel_lookup(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any] | None:
    b = ctx.s.get(m.Booking, op.params["booking_id"])
    d = call(get_tbo().transfer_booking_detail, reference_id=b.data.get("reference")) if b else None
    return _cancelled_lookup(ctx, op, "transfer", d, op.params["supplier_id"])


def _hotel_cancel_booking(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    return _cancel_booking(ctx, op, "hotel", get_tbo().hotel_cancel, op.params["confirmation"])


def _transfer_cancel_booking(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    return _cancel_booking(ctx, op, "transfer", get_tbo().transfer_cancel, op.params["supplier_id"])


def _use_quote(ctx: Ctx, quote_id: str) -> None:
    """The quote behind the new bookings becomes the booked one; the one it replaces is history."""
    for q in ctx.s.query(m.Quote).filter(m.Quote.trip_id == ctx.trip.id):
        if q.id != quote_id and q.status not in ("accepted", "option"):
            continue
        status = "accepted" if q.id == quote_id else "superseded"
        q.status, q.data = status, {**q.data, "status": status}


def _trip_reschedule(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    """Our own record only: the trip's dates (and its must-arrive-by day) follow the bookings that replaced it."""
    data = dict(ctx.trip.data)
    old = data.get("start_date")
    data["start_date"], data["end_date"] = op.params["start"], op.params["end"]
    if data.get("must_arrive_by"):
        data["must_arrive_by"] = op.params["start"] + str(data["must_arrive_by"])[10:]
    ctx.trip.data = data
    _use_quote(ctx, op.params["quote_id"])
    return {"from": old, "to": op.params["start"]}


def _trip_update(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    """Our own record only: who travels, how a name is spelt, or that the trip is off."""
    p = op.params
    for tid, name in (p.get("rename") or {}).items():
        t = ctx.s.get(m.Traveller, tid)
        if t:
            t.data = {**t.data, "full_name": name}
    for t in ctx.travellers(p.get("join") or []):
        t.status, t.data = "active", {**t.data, "status": "active"}
    if drop := set(p.get("drop") or []):
        for t in ctx.travellers(sorted(drop)):
            t.status, t.data = "dropped", {**t.data, "status": "dropped"}
        for b in ctx.s.query(m.Booking).filter_by(trip_id=ctx.trip.id, product="air", status="ticketed"):
            on = b.data.get("travellers") or []
            stay = [x for x in on if x not in drop]
            if len(stay) == len(on):
                continue
            b.amount_paise = b.amount_paise * len(stay) // len(on)
            b.data = {**b.data, "travellers": stay, "pax_order": b.data.get("pax_order") or on}
            if not stay:
                b.status = "pending_airline"
    if p.get("quote_id"):
        _use_quote(ctx, p["quote_id"])
    if p.get("cancel"):
        ctx.trip.status = "cancelled"
        ctx.trip.data = {**ctx.trip.data, "status": "cancelled"}
        for q in ctx.s.query(m.Quote).filter_by(trip_id=ctx.trip.id, status="option"):
            q.status, q.data = "superseded", {**q.data, "status": "superseded"}
    return {k: v for k, v in p.items() if k in ("join", "drop", "rename", "cancel")}


def _group_desk(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    """There is no TBO API for a group block: we record the request for the agent to send to the group desk."""
    opt = ctx.option(op.params["option_id"])
    bid = f"bk_gd_{step.idempotency_key[:12]}"
    if ctx.s.get(m.Booking, bid) is None:
        ctx.s.add(m.Booking(id=bid, trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id, product="hotel",
                            status="requested", amount_paise=op.expected_paise,
                            data={"group_desk": True, "option_id": opt["option_id"], "hotel": opt["hotel_name"],
                                  "rooms": op.params.get("rooms")}))
    return {"booking_id": bid, "requested": True}


def _group_desk_withdraw(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    b = ctx.s.get(m.Booking, step.result["booking_id"])
    if b:
        b.status = "cancelled"
    return {"withdrawn": True}


def _ledger(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    n = 0
    for ml in ctx.diff.money:
        ctx.s.add(m.LineItem(trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id, payer_id=ml.payer_id,
                             traveller_id=ml.traveller_id, kind=ml.kind, amount_paise=ml.amount_paise,
                             description=ml.description))
        n += 1
    return {"lines": n, "total_paise": sum(ml.amount_paise for ml in ctx.diff.money)}


def _notify(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    audit.record(ctx.s, "system", "notify.queued", trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id)
    return {"queued": True}


@dataclass
class Handler:
    run: Callable[[Ctx, Op, m.ExecutionStep], dict[str, Any]]
    lookup: Callable[[Ctx, Op, m.ExecutionStep], dict[str, Any] | None] | None = None
    undo: Callable[[Ctx, Op, m.ExecutionStep], dict[str, Any]] | None = None


HANDLERS: dict[str, Handler] = {
    "hotel.prebook": Handler(_hotel_prebook),
    "hotel.book": Handler(_hotel_book, _hotel_book_lookup, _hotel_cancel),
    "air.farequote": Handler(_air_farequote),
    "air.hold": Handler(_air_hold, _air_hold_lookup, _air_release),
    "air.ticket": Handler(_air_ticket, _air_ticket_lookup),
    "air.change_request": Handler(_air_change_request),
    "hotel.cancel": Handler(_hotel_cancel_booking, _hotel_cancel_lookup),
    "transfer.cancel": Handler(_transfer_cancel_booking, _transfer_cancel_lookup),
    "experience.book": Handler(_experience_book, _experience_lookup, _experience_undo),
    "experience.cancel": Handler(_experience_cancel_booking, _experience_cancel_lookup),
    "trip.reschedule": Handler(_trip_reschedule),
    "trip.update": Handler(_trip_update),
    "transfer.book": Handler(_transfer_book, _transfer_lookup, _transfer_cancel),
    "group_desk.request": Handler(_group_desk, None, _group_desk_withdraw),
    "ledger.post": Handler(_ledger),
    "notify": Handler(_notify),
}
LET_GO = {"air.change_request", "hotel.cancel", "transfer.cancel", "experience.cancel"}  # cancelling what an earlier change booked
LET_GO_KINDS = {"move_trip", "remove_traveller", "cancel_trip"}
READ_ONLY = {"hotel.prebook", "air.farequote", "ledger.post", "notify"}  # safe to simply call again


# ---------------------------------------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------------------------------------

def _run_step(ctx: Ctx, op: Op, step: m.ExecutionStep) -> dict[str, Any]:
    """Run one step to a definite answer. Raises PriceMoved or StepFailed; returns the result when done."""
    policy = get_policy()
    h = HANDLERS[op.op]
    backoff = list(policy.get("execution.backoff_seconds", [1, 3, 9]))
    reconcile = bool(policy.get("execution.reconcile_before_retry", True))
    last = ""
    while step.attempts < policy.max_attempts:
        if step.attempts > 0 and op.op not in READ_ONLY and h.lookup and reconcile:
            found = h.lookup(ctx, op, step)
            audit.record(ctx.s, "system", "step.reconciled", trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id,
                         seq=op.seq, op=op.op, found=bool(found),
                         outcome="reconciled: already booked" if found else "reconciled: not booked, retrying")
            ctx.s.commit()
            if found:
                return {**found, "reconciled": True}
        step.attempts += 1
        step.status = "running"
        ctx.s.commit()
        try:
            return h.run(ctx, op, step)
        except OutcomeUnknown as e:
            last = str(e)
            audit.record(ctx.s, "tbo", "step.outcome_unknown", trip_id=ctx.diff.trip_id,
                         change_id=ctx.diff.change_id, seq=op.seq, op=op.op, attempt=step.attempts, error=last)
            ctx.s.commit()
            if step.attempts < policy.max_attempts:
                sleep(float(backoff[min(step.attempts - 1, len(backoff) - 1)]) if backoff else 0)
    if h.lookup and reconcile and op.op not in READ_ONLY:
        found = h.lookup(ctx, op, step)
        audit.record(ctx.s, "system", "step.reconciled", trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id,
                     seq=op.seq, op=op.op, found=bool(found),
                     outcome="reconciled: already booked" if found else "reconciled: not booked, giving up")
        ctx.s.commit()
        if found:
            return {**found, "reconciled": True}
    raise StepFailed(f"{op.params.get('label', op.op)}: no answer from TBO after {step.attempts} tries ({last})")


def _compensate(ctx: Ctx) -> list[dict[str, Any]]:
    """Undo every done reversible step, newest first. A step that can't be undone is reported, not hidden."""
    out = []
    for st in sorted(ctx.steps.values(), key=lambda x: x.seq, reverse=True):
        if st.status != "done":
            continue
        op = ctx.diff.ops[st.seq - 1]
        h = HANDLERS[op.op]
        if op.op in READ_ONLY:
            continue
        if not op.reversible or h.undo is None:
            ctx.needs_attention.append(f"Kept: {op.params.get('label', op.op)} (can't be undone without a charge)")
            out.append({"seq": st.seq, "op": op.op, "kept": True})
            continue
        try:
            res = h.undo(ctx, op, st)
            st.status = "compensated"
            st.result = {**st.result, "compensation": res}
            out.append({"seq": st.seq, "op": op.op, "undone": res})
            audit.record(ctx.s, "system", "step.compensated", trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id,
                         seq=st.seq, op=op.op, **{k: v for k, v in res.items() if k != "seq"})
        except (StepFailed, OutcomeUnknown, PriceMoved, TboError) as e:
            st.result = {**st.result, "compensation_error": str(e)}
            ctx.needs_attention.append(f"Could not undo: {op.params.get('label', op.op)} ({e}). Cancel it by hand.")
            out.append({"seq": st.seq, "op": op.op, "undo_failed": str(e)})
            audit.record(ctx.s, "system", "step.compensation_failed", trip_id=ctx.diff.trip_id,
                         change_id=ctx.diff.change_id, seq=st.seq, op=op.op, error=str(e))
        ctx.s.commit()
    return out


def _ledger_for_partial(ctx: Ctx) -> None:
    """After a failure, post money only for what was really kept, plus any cancellation charges."""
    quote_id = next((o.params.get("quote_id") for o in ctx.diff.ops if o.params.get("quote_id")), None)
    q = ctx.s.get(m.Quote, quote_id) if quote_id else None
    kept = ctx.s.query(m.Booking).filter(m.Booking.change_id == ctx.diff.change_id,
                                         m.Booking.status.in_(("ticketed", "confirmed", "held"))).all()
    for b in kept:
        travellers = set(b.data.get("travellers") or [])
        for ln in (q.data["lines"] if q else []):
            if ln["option_id"] != b.data.get("option_id"):
                continue
            share = ln["amount_paise"]
            if travellers:
                n = len(set(ln["travellers"]) & travellers)
                if not n:
                    continue
                share = ln["amount_paise"] * n // max(1, len(ln["travellers"]))
            ctx.s.add(m.LineItem(trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id, booking_id=b.id,
                                 payer_id=ln["payer_id"], kind="charge", amount_paise=share,
                                 description=f"{ln['description']} (kept after a failed change)"))
    payer = str(get_policy().get("money.rollback_penalty_payer", "agency"))
    for p in ctx.penalties:
        ctx.s.add(m.LineItem(trip_id=ctx.diff.trip_id, change_id=ctx.diff.change_id, booking_id=p["booking_id"],
                             payer_id=payer, kind="penalty", amount_paise=p["amount_paise"],
                             description=p["description"]))


def _summary(row: m.Change, steps: list[m.ExecutionStep], **extra: Any) -> dict[str, Any]:
    return {"change_id": row.id, "status": row.status,
            "steps": [{"seq": st.seq, "op": st.op, "status": st.status, "attempts": st.attempts,
                       "result": st.result} for st in sorted(steps, key=lambda x: x.seq)], **extra}


def _stop(ctx: Ctx, row: m.Change, op: Op, st: m.ExecutionStep, e: PriceMoved | StepFailed) -> dict[str, Any]:
    """A step failed for good: undo what can be undone, post only what was kept, and say what needs the agent."""
    s, moved = ctx.s, isinstance(e, PriceMoved)
    st.status = "failed"
    st.result = {**(st.result or {}), "error": str(e)}
    if isinstance(e, PriceMoved):
        st.result = {**st.result, "price_moved": True, "expected_paise": e.expected_paise, "now_paise": e.now_paise}
    s.commit()
    undone = _compensate(ctx)
    _ledger_for_partial(ctx)
    row.status = "failed" if ctx.needs_attention else ("voided" if moved else "rolled_back")
    event = "change.voided" if moved else f"change.{row.status}"
    extra = {} if moved else {"needs_attention": ctx.needs_attention}
    audit.record(s, "system", event, trip_id=ctx.diff.trip_id, change_id=row.id, seq=op.seq, reason=str(e), **extra)
    s.commit()
    return _summary(row, list(ctx.steps.values()), undone=undone, needs_attention=ctx.needs_attention,
                    reason=f"Price moved: {e}. Re-approve the new price." if moved else str(e))


def execute(s: Session, change_id: str, token: str, actor: str = "agent") -> dict:
    row, diff = load_diff(s, change_id)
    existing = s.query(m.ExecutionStep).filter_by(change_id=change_id).all()
    if row.status in TERMINAL and existing:
        # Same execute sent twice (a double click, a retry from the browser): answer with what happened.
        audit.record(s, actor, "change.execute_repeat", trip_id=diff.trip_id, change_id=change_id, status=row.status)
        s.commit()
        return _summary(row, existing, repeat=True)
    if get_policy().kill_switch:
        raise ExecutionBlocked("Kill switch is on: nothing executes")
    if row.status not in ("approved", "executing"):
        raise ExecutionBlocked(f"Change is {row.status}, not approved")
    trip = s.get(m.Trip, diff.trip_id)
    assert trip is not None
    try:
        tokens.verify(token, diff, trip.version)
    except tokens.TokenError as e:
        audit.record(s, actor, "change.token_rejected", trip_id=diff.trip_id, change_id=change_id, reason=str(e))
        s.commit()  # keep the rejection in the audit log even though the request fails
        raise ExecutionBlocked(str(e)) from e

    by_seq = {st.seq: st for st in existing}
    for op in diff.ops:
        if op.seq not in by_seq:
            st = m.ExecutionStep(change_id=change_id, seq=op.seq, op=op.op,
                                 idempotency_key=idempotency_key(change_id, op.seq, op.op), status="pending",
                                 attempts=0, result={})
            s.add(st)
            by_seq[op.seq] = st
    row.status = "executing"
    audit.record(s, actor, "change.executing", trip_id=diff.trip_id, change_id=change_id)
    s.commit()

    ctx = Ctx(s=s, diff=diff, trip=trip, steps=by_seq, actor=actor)
    for op in diff.ops:
        st = by_seq[op.seq]
        if st.status in ("done", "skipped"):
            continue  # never run a done step twice
        try:
            res = _run_step(ctx, op, st)
        except (PriceMoved, StepFailed) as e:
            if op.op not in LET_GO or diff.kind not in LET_GO_KINDS:
                return _stop(ctx, row, op, st, e)
            st.status = "failed"
            st.result = {**(st.result or {}), "error": str(e)}
            ctx.needs_attention.append(f"TBO refused: {op.params.get('label', op.op)} ({e}). Cancel it by hand, "
                                       "and hold its refund until it is cancelled.")
            audit.record(s, "system", "step.needs_attention", trip_id=diff.trip_id, change_id=change_id, seq=op.seq,
                         op=op.op, error=str(e))
            s.commit()
            continue
        st.status = "done"
        st.result = {**(st.result or {}), **res}
        audit.record(s, "system", "step.done", trip_id=diff.trip_id, change_id=change_id, seq=op.seq, op=op.op,
                     attempts=st.attempts)
        s.commit()

    trip.version += 1
    if diff.kind == "book_quote":  # the page tells a booked trip from a quoted one by these
        trip.status = "booked"
        trip.data = {**trip.data, "status": "booked"}
        quote_id = next((o.params.get("quote_id") for o in diff.ops if o.params.get("quote_id")), None)
        q = s.get(m.Quote, quote_id) if quote_id else None
        if q is not None:
            q.status = "accepted"
            q.data = {**q.data, "status": "accepted"}
    row.status = "done"
    audit.record(s, actor, "change.done", trip_id=diff.trip_id, change_id=change_id, trip_version=trip.version)
    s.commit()
    return _summary(row, list(by_seq.values()), trip_version=trip.version, needs_attention=ctx.needs_attention)
