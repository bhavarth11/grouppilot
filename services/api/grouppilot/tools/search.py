"""Supplier searches through the TBO adapter. Prices only ever come from these results: the copilot never
types a price itself."""

from __future__ import annotations

import math
from datetime import date, datetime, time
from datetime import date as Date
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..adapters.tbo import get_tbo
from ..contracts.quote import ExperienceOption, FlightOption, HotelOption, SupplierRef, TransferOption
from ..contracts.tools import SearchFlightsIn, SearchHotelsIn, SearchTransfersIn
from ..core import models as m
from .registry import ToolContext, ToolResult, tool

MAX_PNR = 9


def _next_option_id(s: Session, trip_id: str, prefix: str) -> str:
    n = s.query(m.SearchOption).filter_by(trip_id=trip_id, product={"F": "air", "H": "hotel", "T": "transfer", "E": "experience"}[prefix]).count()
    return f"{prefix}{n + 1}"


def _save(s: Session, trip_id: str, product: str, option: Any) -> None:
    s.add(m.SearchOption(trip_id=trip_id, option_id=option.option_id, product=product,
                         data=option.model_dump(mode="json")))
    s.flush()


def _paise(x: float) -> int:
    return int(round(float(x) * 100))


def _dt(s: str | None) -> datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%d-%m-%Y %H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


@tool("search_flights", "Search TBO for flights on one route and date for a number of travellers. Groups larger "
      "than 9 are fine: TBO seats at most 9 per booking, so GroupPilot prices per traveller and splits into PNRs of "
      "at most 9 later. Returns options with an option_id to use in build_quote.", "read", SearchFlightsIn)
def search_flights(ctx: ToolContext, args: SearchFlightsIn) -> ToolResult:
    tbo = get_tbo()
    sample = min(args.pax, MAX_PNR)
    resp = tbo.air_search(args.origin, args.destination, args.date, adults=sample)
    arrive_by = time.fromisoformat(args.arrive_by) if args.arrive_by else None
    options: list[FlightOption] = []
    for r in (resp.get("Results") or [[]])[0]:
        seg = r["Segments"][0][0]
        dep, arr = _dt(seg["Origin"]["DepTime"]), _dt(seg["Destination"]["ArrTime"])
        if arrive_by and arr and arr.time() > arrive_by:
            continue
        per_pax = _paise(r["Fare"]["PublishedFare"]) // sample
        opt = FlightOption(
            option_id=_next_option_id(ctx.session, args.trip_id, "F"),
            origin=args.origin, destination=args.destination,
            airline=seg["Airline"]["AirlineName"], flight_number=f'{seg["Airline"]["AirlineCode"]} {seg["Airline"]["FlightNumber"]}',
            departs_at=dep, arrives_at=arr, is_lcc=bool(r["IsLCC"]), can_hold=not r["IsLCC"],
            last_ticket_date=_dt(r.get("LastTicketDate")), seats_shown=int(seg.get("NoOfSeatAvailable", 0)),
            pax=args.pax, per_pax_paise=per_pax, total_paise=per_pax * args.pax,
            cancellation=((r.get("MiniFareRules") or [[{}]])[0][0] or {}).get("Details"),
            ref=SupplierRef(trace_id=resp.get("TraceId"), result_index=r["ResultIndex"],
                            raw={"flight_key": r.get("_FlightKey"), "searched_pax": sample}),
        )
        _save(ctx.session, args.trip_id, "air", opt)
        options.append(opt)
    pnrs = math.ceil(args.pax / MAX_PNR)
    compact = [{
        "option_id": o.option_id, "flight": o.flight_number, "airline": o.airline,
        "departs": o.departs_at.strftime("%H:%M"), "arrives": o.arrives_at.strftime("%H:%M"),
        "per_pax_inr": o.per_pax_paise // 100, "total_inr": o.total_paise // 100,
        "low_cost": o.is_lcc, "can_hold": o.can_hold, "seats_shown": o.seats_shown,
    } for o in options]
    note = (f"{args.pax} travellers need {pnrs} PNRs of at most 9. Low-cost fares can't be held; they are ticketed "
            "only once paid. Full-service fares can be held until their last ticketing date.")
    return ToolResult({"route": f"{args.origin}-{args.destination}", "date": args.date.isoformat(), "pax": args.pax,
                       "options": compact, "note": note},
                      f"Searched {args.origin} to {args.destination} on {args.date:%d %b} for {args.pax}: "
                      f"{len(options)} flights" + (f" landing by {args.arrive_by}" if args.arrive_by else ""))


@tool("search_hotels", "Search TBO hotels in a city for a number of rooms and nights. Returns each hotel's room "
      "and rate options (refundable or not, cancel-by deadline) with an option_id to use in build_quote.",
      "read", SearchHotelsIn)
def search_hotels(ctx: ToolContext, args: SearchHotelsIn) -> ToolResult:
    tbo = get_tbo()
    codes = [h["HotelCode"] for h in tbo.hotel_codes(args.city_code)]
    details = {d["HotelCode"]: d for d in tbo.hotel_details(codes)} if codes else {}
    resp = tbo.hotel_search(codes, args.check_in, args.check_out, args.rooms, args.adults_per_room,
                            args.refundable_only) if codes else {"HotelResult": []}
    nights = (args.check_out - args.check_in).days
    options: list[HotelOption] = []
    for hr in resp.get("HotelResult") or []:
        d = details.get(hr["HotelCode"], {})
        for room in hr["Rooms"]:
            total = _paise(room["TotalFare"])
            opt = HotelOption(
                option_id=_next_option_id(ctx.session, args.trip_id, "H"),
                hotel_code=hr["HotelCode"], hotel_name=d.get("HotelName", hr["HotelCode"]),
                stars=int(d.get("HotelRating", 0) or 0), area=str(d.get("Address", "")),
                room_name=room["Name"][0], rooms=args.rooms, nights=nights, meal=room.get("Inclusion", ""),
                refundable=bool(room["IsRefundable"]), cancel_by=_dt(room.get("LastCancellationDeadline")) if room["IsRefundable"] else None,
                total_paise=total, per_room_night_paise=total // max(1, args.rooms * nights),
                notes=d.get("Description"),
                ref=SupplierRef(booking_code=room["BookingCode"]),
            )
            _save(ctx.session, args.trip_id, "hotel", opt)
            options.append(opt)
    compact = [{
        "option_id": o.option_id, "hotel": o.hotel_name, "stars": o.stars, "area": o.area, "room": o.room_name,
        "refundable": o.refundable, "cancel_by": o.cancel_by.strftime("%d %b %H:%M") if o.cancel_by else None,
        "per_room_night_inr": o.per_room_night_paise // 100, "total_inr": o.total_paise // 100, "notes": o.notes,
    } for o in options]
    hotels = len({o.hotel_code for o in options})
    return ToolResult({"city": args.city_code, "rooms": args.rooms, "nights": nights, "options": compact,
                       "note": "Totals include GST for all rooms and nights. Each room is its own booking at TBO, "
                               "with its own cancellation deadline."},
                      f"Searched hotels in {args.city_code} for {args.rooms} rooms, {nights} nights: "
                      f"{len(options)} rates at {hotels} hotels")


@tool("search_transfers", "Search airport transfers in the destination city for a number of travellers. Returns "
      "vehicle options with an option_id to use in build_quote.", "read", SearchTransfersIn)
def search_transfers(ctx: ToolContext, args: SearchTransfersIn) -> ToolResult:
    resp = get_tbo().transfer_search(args.city_code, args.date, args.pax)
    options: list[TransferOption] = []
    for r in resp.get("TransferResult") or []:
        opt = TransferOption(
            option_id=_next_option_id(ctx.session, args.trip_id, "T"), service_date=args.date, vehicle=r["Vehicle"],
            vehicles=int(r["VehiclesNeeded"]), max_pax=int(r["MaxPax"]), total_paise=_paise(r["Price"]["TotalFare"]),
            cancellation=r.get("CancellationPolicy", ""),
            ref=SupplierRef(trace_id=resp.get("TraceId"), result_index=r["ResultIndex"],
                            raw={"transfer_code": r.get("TransferCode"), "per_vehicle": r["Price"].get("PerVehicle")}),
        )
        _save(ctx.session, args.trip_id, "transfer", opt)
        options.append(opt)
    compact = [{"option_id": o.option_id, "vehicle": o.vehicle, "vehicles": o.vehicles,
                "total_inr": o.total_paise // 100, "cancellation": o.cancellation} for o in options]
    return ToolResult({"city": args.city_code, "date": args.date.isoformat(), "pax": args.pax, "options": compact},
                      f"Searched transfers in {args.city_code} for {args.pax}: {len(options)} options")


def get_option(s: Session, trip_id: str, option_id: str) -> m.SearchOption:
    row = s.query(m.SearchOption).filter_by(trip_id=trip_id, option_id=option_id).one_or_none()
    if row is None:
        raise ValueError(f"Unknown option_id {option_id}. Use an option_id from a search in this trip.")
    return row


def parse_day(x: str | date) -> date:
    return x if isinstance(x, date) else date.fromisoformat(x)


class SearchExperiencesIn(BaseModel):
    trip_id: str
    city_code: str = Field(description="Destination city code, e.g. GOA-IN")
    date: Date
    pax: int = Field(ge=1)


@tool("search_experiences", "Search things to do in the destination city on a date for the whole group: a boat trip, "
      "a group dinner. Only returns experiences with room for everyone. Each has an option_id.", "read",
      SearchExperiencesIn)
def search_experiences(ctx: ToolContext, args: SearchExperiencesIn) -> ToolResult:
    resp = get_tbo().experience_search(args.city_code, args.date, args.pax)
    # On the day everyone arrives, only what starts after the time they must be there by.
    trip = ctx.session.get(m.Trip, args.trip_id)
    arrive_by = str((trip.data if trip else {}).get("must_arrive_by") or "")
    first_day = trip is not None and str(trip.data.get("start_date"))[:10] == args.date.isoformat()
    after = arrive_by[11:16] if first_day else ""
    options: list[ExperienceOption] = []
    for r in resp.get("ExperienceResult") or []:
        if r["StartsAt"] < after:
            continue
        opt = ExperienceOption(
            option_id=_next_option_id(ctx.session, args.trip_id, "E"), name=r["Name"], service_date=args.date,
            starts=r["StartsAt"], hours=r["Hours"], pax=args.pax, total_paise=_paise(r["Price"]["TotalFare"]),
            per_pax_paise=_paise(r["Price"]["PerPerson"]), cancellation=r.get("CancellationPolicy", ""),
            ref=SupplierRef(raw={"experience_code": r["ExperienceCode"]}))
        _save(ctx.session, args.trip_id, "experience", opt)
        options.append(opt)
    compact = [{"option_id": o.option_id, "name": o.name, "starts": o.starts, "code": o.ref.raw["experience_code"],
                "per_person_inr": o.per_pax_paise // 100, "total_inr": o.total_paise // 100} for o in options]
    return ToolResult({"city": args.city_code, "date": args.date.isoformat(), "pax": args.pax, "options": compact},
                      f"Searched things to do in {args.city_code} on {args.date:%d %b} for {args.pax}: "
                      f"{len(options)} options")
