"""Plans changed: the client wants to move a booked trip. Compare a few options, then propose one change.

The most common post-booking request on a group trip is "can we move it?". GroupPilot answers it the way an agent
would, with TBO's numbers only:

1. What it costs to let go of what is booked today: TBO's GetCancellationCharges for each ticketed PNR, the
   hotel's cancellation policy in force today, and each transfer's free-cancellation window.
2. What each alternative costs: the same searches as the first plan, on new dates (and, for one option, another
   hotel with meeting space). The options come from policy ``replan.options``.
3. One comparison per option: cancellation charges, the price difference against what was paid, the extra the
   client pays, the new per-head price against the budget, and whether everyone still lands in time.

TBO has no amend call for a hotel or transfer, and a ticket can't be moved in place, so a change of plans is
cancel and rebook. The proposed change books the new trip first (reversible steps first, new tickets after) and
cancels the old bookings last: if the new trip can't be booked, the original is still in place. If TBO then refuses
to cancel an old booking, the new trip stays and that booking is listed for the agent. Old tickets go to the airline
as change requests and stay pending until the airline works them.

Money: every payer gets back what they paid for the old trip and pays their share of the new one under the same
payer rules. Cancellation charges fall on the trip's sponsor, who asked for the change. Nothing here writes to TBO.
"""

from __future__ import annotations

import math
import re
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..adapters.tbo import get_tbo
from ..contracts.change import ChangeDiff, MoneyLine, Op
from ..contracts.quote import PayerTotal, Quote
from ..core import audit
from ..core import models as m
from ..core.money import inr
from ..core.policy import get_policy
from ..tools import registry
from ..tools.quote import BuildQuoteIn, build
from .propose import build_ops
from .token import diff_sha256

LIVE = ("ticketed", "held", "confirmed")
VENUE = re.compile(r"(?<!no )(?:conference hall|hall for|meeting rooms?|ballroom)", re.I)
DEFAULT_OPTIONS = [{"shift_days": 7, "hotel": "same"}, {"shift_days": 7, "hotel": "other_with_venue"},
                   {"shift_days": 14, "hotel": "same"}]


class NothingBooked(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _demo_now() -> datetime:
    """Today as TBO sees it: the mock's clock in the demo, the real clock against TBO."""
    try:
        from ..ops.demo import _sim

        return datetime.fromisoformat(_sim("GET", "/state")["now"])
    except Exception:  # not the mock: TBO's own clock is the real one
        return _now()


def _inner(r: dict[str, Any]) -> dict[str, Any]:
    return r.get("Response", r) if isinstance(r, dict) else {}


def _paise(x: Any) -> int:
    return int(round(float(x or 0) * 100))


# --- 1. what letting go of today's bookings costs -------------------------------------------------------

def live_bookings(s: Session, trip_id: str) -> list[m.Booking]:
    return (s.query(m.Booking).filter(m.Booking.trip_id == trip_id, m.Booking.status.in_(LIVE))
            .order_by(m.Booking.product, m.Booking.id).all())


def live_tickets(b: m.Booking) -> dict[str, int]:
    """TicketId of each traveller still on this PNR. Passengers come back in the order we sent them."""
    d = _inner(get_tbo().air_booking_details(booking_id=b.data["booking_id"]) or {})
    pax = d.get("FlightItinerary", d).get("Passenger") or []
    order = b.data.get("pax_order") or b.data.get("travellers") or []
    on = set(b.data.get("travellers") or [])
    return {t: p["Ticket"]["TicketId"] for t, p in zip(order, pax, strict=False) if t in on and p.get("Ticket")}


def _hotel_charge(detail: dict[str, Any], now: datetime) -> int:
    """The hotel's charge for cancelling now: the last CancelPolicies row whose FromDate has passed."""
    total = float(detail.get("TotalFare") or 0)
    rows = []
    for p in detail.get("CancelPolicies") or []:
        try:
            rows.append((datetime.strptime(p["FromDate"], "%d-%m-%Y %H:%M:%S"), p))
        except (KeyError, ValueError):
            continue
    in_force = [p for at, p in sorted(rows, key=lambda r: r[0]) if at <= now]
    if not in_force:
        return 0
    p = in_force[-1]
    if p.get("ChargeType") == "Fixed":
        return _paise(min(float(p.get("CancellationCharge") or 0), total))
    return _paise(total * float(p.get("CancellationCharge") or 0) / 100)


def cancellation_costs(s: Session, trip_id: str) -> dict[str, Any]:
    """Ask TBO what cancelling each live booking would cost today. Read only."""
    tbo, now = get_tbo(), _demo_now()
    lines: list[dict[str, Any]] = []
    for b in live_bookings(s, trip_id):
        if b.product == "air":
            if b.status != "ticketed":
                raise ValueError(f"PNR {b.data.get('pnr')} is {b.status}; finish ticketing before moving the trip")
            if b.data.get("pax_order"):  # some travellers already left this PNR: price only the tickets still live
                r = _inner(tbo.air_cancellation_charges(b.data["booking_id"], 2, list(live_tickets(b).values())))
            else:
                r = _inner(tbo.air_cancellation_charges(b.data["booking_id"]))
            charge = _paise(r.get("CancellationCharge"))
            what = f"{b.data.get('flight')} PNR {b.data.get('pnr')}"
            source = "TBO GetCancellationCharges"
        elif b.product == "hotel":
            d = tbo.hotel_booking_detail(reference_id=b.data.get("reference"))
            d = d.get("BookingDetail", d) if isinstance(d, dict) else {}
            charge = _hotel_charge(d, now)
            what = f"{b.data.get('rooms')} rooms at {b.data.get('hotel')}"
            source = "hotel cancellation policy"
        else:
            experience = b.product == "experience"
            d = (tbo.experience_booking_detail(b.data["reference"]) if experience
                 else tbo.transfer_booking_detail(reference_id=b.data.get("reference")))
            d = d.get("BookingDetail", d) if isinstance(d, dict) else {}
            until = d.get("FreeCancellationUntil")
            free = bool(until) and now <= datetime.fromisoformat(str(until))
            charge = 0 if free else b.amount_paise
            what = b.data["name"] if experience else f"{b.data.get('vehicle')} transfer"
            source = f"{b.product} free-cancellation window"
        lines.append({"booking_id": b.id, "product": b.product, "what": what, "paid_paise": b.amount_paise,
                      "charge_paise": min(charge, b.amount_paise), "source": source})
    return {"lines": lines, "charge_paise": sum(x["charge_paise"] for x in lines),
            "paid_paise": sum(x["paid_paise"] for x in lines)}


def booked_quote(s: Session, trip_id: str) -> m.Quote | None:
    return (s.query(m.Quote).filter_by(trip_id=trip_id, status="accepted")
            .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())


# --- 2. what each alternative costs ---------------------------------------------------------------------

def _search(ctx: registry.ToolContext, name: str, **args: Any) -> list[dict[str, Any]]:
    r = registry.call(ctx, name, args)
    if not r.ok:
        raise RuntimeError(r.summary)
    return r.data["options"]


def with_markup(paise: int) -> int:
    """A supplier price as the client pays it, in whole rupees."""
    return _rupees(round(paise * (1 + BuildQuoteIn.model_fields["markup_pct"].default / 100)))


def plan_for(s: Session, trip_id: str, start: date, end: date, hotel_rule: str, current_hotel: str | None,
             on_step: Any = None) -> dict[str, Any]:
    """The first plan's searches on new dates, priced as a quote kept aside (status "option")."""
    from ..copilot.scripted import RETURN_AFTER, _pick_flight

    ctx = registry.ToolContext(session=s, actor="copilot", trip_id=trip_id)

    def step(name: str, **args: Any) -> list[dict[str, Any]]:
        out = _search(ctx, name, **args)
        if on_step:
            on_step(name, f"{name.replace('_', ' ')} {args.get('origin', '')}{args.get('destination', '')} "
                          f"{args.get('date') or args.get('check_in')}: {len(out)} options".replace("  ", " "), True)
        return out

    trip = registry.call(ctx, "get_trip", {"trip_id": trip_id}).data
    dest, city = trip["destination"], trip["destination_city_code"]
    arrive_by = trip["must_arrive_by"][11:16] if trip.get("must_arrive_by") else None
    items: list[dict[str, Any]] = []
    late: list[str] = []
    flights: list[str] = []
    for origin, n in sorted(trip["by_origin"].items(), key=lambda kv: -kv[1]):
        out = step("search_flights", trip_id=trip_id, origin=origin, destination=dest, date=start.isoformat(), pax=n,
                   arrive_by=arrive_by)
        back = step("search_flights", trip_id=trip_id, origin=dest, destination=origin, date=end.isoformat(), pax=n)
        if not out or not back:
            raise RuntimeError(f"No seats for the {origin} group on {start:%d %b} or {end:%d %b}")
        f = _pick_flight(out)
        if arrive_by and f["arrives"] > arrive_by:
            late.append(origin)
        r = _pick_flight([o for o in back if o["departs"] >= RETURN_AFTER] or back)
        items += [{"option_id": f["option_id"], "travellers": f"origin:{origin}"},
                  {"option_id": r["option_id"], "travellers": f"origin:{origin}"}]
        flights.append(f"{origin} {f['flight']} landing {f['arrives']}")
        for day in (start, end):
            t = _search(ctx, "search_transfers", trip_id=trip_id, city_code=city, date=day.isoformat(), pax=n)
            if t:
                items.append({"option_id": min(t, key=lambda o: o["total_inr"])["option_id"],
                              "travellers": f"origin:{origin}"})
    # Things to do: whatever is booked today moves with the trip if it has room that day. The rest is offered.
    todo = _search(ctx, "search_experiences", trip_id=trip_id, city_code=city, date=start.isoformat(),
                   pax=trip["travellers"])
    todo = [e for e in todo if e["starts"] >= (arrive_by or "")]  # everyone has landed by then
    booked_codes = {b.data["code"]: b.data["name"] for b in live_bookings(s, trip_id) if b.product == "experience"}
    items += [{"option_id": e["option_id"], "travellers": "all"} for e in todo if e["code"] in booked_codes]
    on_sale = {e["code"] for e in todo}
    lost = [name for code, name in booked_codes.items() if code not in on_sale]
    things = [{"option_id": e["option_id"], "name": e["name"], "starts": e["starts"], "code": e["code"],
               "included": e["code"] in booked_codes, "per_head_paise": with_markup(e["per_person_inr"] * 100),
               "total_paise": with_markup(e["total_inr"] * 100)} for e in todo]
    infants = trip["pax_types"].get("infant", 0)
    rooms = math.ceil((trip["travellers"] - infants) / 2)
    hotels = step("search_hotels", trip_id=trip_id, city_code=city, check_in=start.isoformat(),
                  check_out=end.isoformat(), rooms=rooms)
    pool = [h for h in hotels if h["refundable"]] or hotels
    if hotel_rule == "same":
        pool = [h for h in pool if h["hotel"] == current_hotel]
    else:
        pool = [h for h in pool if h["hotel"] != current_hotel and VENUE.search(h.get("notes") or "")]
    if not pool:
        raise RuntimeError(f"No hotel with {rooms} rooms fits '{hotel_rule}' on {start:%d %b}")
    h = min(pool, key=lambda o: o["total_inr"])
    items.append({"option_id": h["option_id"], "travellers": "all"})

    # Price and check the new plan against the new dates: arrival checks read the trip's must-arrive-by time.
    row = s.get(m.Trip, trip_id)
    saved = row.data
    moved = dict(saved, start_date=start.isoformat(), end_date=end.isoformat())
    if saved.get("must_arrive_by"):
        moved["must_arrive_by"] = start.isoformat() + saved["must_arrive_by"][10:]
    row.data = moved
    try:
        quote, view = build(s, BuildQuoteIn(trip_id=trip_id, items=items))
    finally:
        row.data = saved
    data = {**quote.model_dump(mode="json"), "status": "option",
            "plan_change": {"start": start.isoformat(), "end": end.isoformat(), "hotel": h["hotel"]}}
    s.add(m.Quote(id=quote.id, trip_id=trip_id, status="option", total_paise=quote.total_paise, data=data))
    s.flush()
    return {"quote_id": quote.id, "start": start.isoformat(), "end": end.isoformat(), "hotel": h["hotel"],
            "hotel_stars": h["stars"], "hotel_area": h["area"], "hotel_notes": h.get("notes"), "room": h["room"],
            "cancel_by": h.get("cancel_by"), "total_paise": quote.total_paise, "per_head_paise": quote.per_head_paise,
            "things_to_do": things, "lost_experiences": lost, "late_groups": late, "flights": flights, "warnings": view["warnings"]}


# --- 3. the comparison ----------------------------------------------------------------------------------

def _budget_paise(trip: m.Trip) -> int | None:
    hit = re.search(r"(\d+(?:\.\d+)?)\s*k\s*(?:a|per)\s*head", str(trip.data.get("brief") or ""), re.I)
    return int(float(hit.group(1)) * 1000 * 100) if hit else None


def _rupees(paise: int) -> int:
    """Round to whole rupees, half up, still in paise."""
    return (paise + 50) // 100 * 100


def compare(s: Session, trip_id: str, shifts: list[int] | None = None, on_step: Any = None) -> dict[str, Any]:
    """Price each policy option for moving the trip. Read only: nothing is booked or cancelled."""
    trip = s.get(m.Trip, trip_id)
    if trip is None:
        raise ValueError(f"No trip {trip_id}")
    if not live_bookings(s, trip_id):
        raise NothingBooked("Nothing is booked on this trip yet, so there is nothing to move")
    old = booked_quote(s, trip_id)
    paid = old.total_paise if old else sum(b.amount_paise for b in live_bookings(s, trip_id))
    costs = cancellation_costs(s, trip_id)
    hotel = next((b.data.get("hotel") for b in live_bookings(s, trip_id) if b.product == "hotel"), None)
    start, end = date.fromisoformat(trip.data["start_date"]), date.fromisoformat(trip.data["end_date"])
    specs = get_policy().get("replan.options", DEFAULT_OPTIONS)
    if shifts:
        specs = [x for x in specs if int(x["shift_days"]) in shifts] or specs
    budget = _budget_paise(trip)
    heads = len(s.query(m.Traveller).filter_by(trip_id=trip_id, status="active").all())
    options = []
    for i, spec in enumerate(specs, 1):
        d = timedelta(days=int(spec["shift_days"]))
        p = plan_for(s, trip_id, start + d, end + d, spec["hotel"], hotel, on_step)
        # Compare in whole rupees so the chat, the cards and the arithmetic between them always agree.
        diff = _rupees(p["total_paise"]) - _rupees(paid)
        options.append({**p, "n": i, "label": f"Option {i}", "same_hotel": spec["hotel"] == "same",
                        "cancellation_paise": costs["charge_paise"], "price_diff_paise": diff,
                        "extra_paise": diff + costs["charge_paise"],
                        "per_head_after_paise": _rupees((p["total_paise"] + costs["charge_paise"]) // max(1, heads)),
                        "budget_paise": budget})
    current = {"start": start.isoformat(), "end": end.isoformat(), "hotel": hotel, "paid_paise": paid,
               "quote_id": old.id if old else None}
    batch = uuid.uuid4().hex[:8]
    for o in options:  # the trip page reads the comparison back from the option quotes
        q = s.get(m.Quote, o["quote_id"])
        q.data = {**q.data, "plan_change": {**q.data["plan_change"], **o, "batch": batch, "current": current,
                                            "cancellation": costs, "travellers": heads}}
    s.flush()
    return {"trip_id": trip_id, "current": current, "cancellation": costs, "options": options, "travellers": heads}


def latest_comparison(s: Session, trip_id: str) -> dict[str, Any] | None:
    """The last comparison still open (its options not yet chosen or replaced), for the trip page."""
    rows = (s.query(m.Quote).filter_by(trip_id=trip_id, status="option")
            .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).all())
    rows = [r for r in rows if (r.data.get("plan_change") or {}).get("batch")]
    if not rows:
        return None
    batch = rows[0].data["plan_change"]["batch"]
    opts = sorted((r.data["plan_change"] for r in rows if r.data["plan_change"]["batch"] == batch),
                  key=lambda o: o["n"])
    first = opts[0]
    keep = ("n", "quote_id", "start", "end", "hotel", "hotel_stars", "hotel_area", "hotel_notes", "room", "cancel_by",
            "total_paise", "same_hotel", "cancellation_paise", "price_diff_paise", "extra_paise",
            "per_head_after_paise", "budget_paise", "late_groups", "flights", "things_to_do", "lost_experiences")
    open_change = (s.query(m.Change).filter(m.Change.trip_id == trip_id, m.Change.kind == "move_trip",
                                            m.Change.status.in_(("proposed", "approved"))).first())
    picked = next((op["params"].get("option_id") or op["params"].get("quote_id") for op in open_change.diff["ops"]
                   if op["op"] == "trip.reschedule"), None) if open_change else None
    return {"current": first["current"], "cancellation": first["cancellation"], "travellers": first["travellers"],
            "options": [{k: o.get(k) for k in keep} for o in opts], "picked_quote_id": picked,
            "change_id": open_change.id if open_change else None}


def cancel_ops(s: Session, trip_id: str, costs: dict[str, Any], why: str) -> list[dict[str, Any]]:
    """One step per live booking to cancel it with TBO, labelled with what it costs today."""
    ops: list[dict[str, Any]] = []
    by_id = {b.id: b for b in live_bookings(s, trip_id)}
    for ln in costs["lines"]:
        b = by_id[ln["booking_id"]]
        fee = f"{inr(ln['charge_paise'])} charge" if ln["charge_paise"] else "no charge"
        if b.product == "air":
            part = {"request_type": 2, "ticket_ids": list(live_tickets(b).values())} if b.data.get("pax_order") else {}
            ops.append(dict(op="air.change_request", params={
                "booking_id": b.id, "tbo_booking_id": b.data["booking_id"], "pnr": b.data["pnr"], **part,
                "cancellation_type": 3, "remarks": why, "label": f"Cancel {ln['what']} with the airline ({fee})"},
                reversible=False, expected_paise=ln["charge_paise"]))
        elif b.product == "hotel":
            ops.append(dict(op="hotel.cancel", params={
                "booking_id": b.id, "confirmation": b.data["confirmation"],
                "label": f"Cancel {ln['what']} ({fee})"}, reversible=False, expected_paise=ln["charge_paise"]))
        else:
            ops.append(dict(op=f"{b.product}.cancel", params={
                "booking_id": b.id, "supplier_id": b.data["supplier_id"],
                "label": f"Cancel the {ln['what']} ({fee})"}, reversible=False, expected_paise=ln["charge_paise"]))
    return ops


# --- the change -----------------------------------------------------------------------------------------

def with_lines(quote: Quote, extra: Quote) -> Quote:
    """One quote with another's lines added, its totals and payer shares recomputed."""
    lines = [*quote.lines, *extra.lines]
    total = sum(ln.amount_paise for ln in lines)
    supplier = quote.supplier_total_paise + extra.supplier_total_paise
    by: dict[str, int] = defaultdict(int)
    for ln in lines:
        by[ln.payer_id] += ln.amount_paise
    names = {b.payer_id: b.payer_name for b in [*quote.by_payer, *extra.by_payer]}
    heads = len({t for ln in lines for t in ln.travellers})
    return quote.model_copy(update={
        "lines": lines, "supplier_total_paise": supplier, "total_paise": total, "markup_paise": total - supplier,
        "per_head_paise": total // max(1, heads),
        "by_payer": [PayerTotal(payer_id=p, payer_name=names.get(p, p), amount_paise=a)
                     for p, a in sorted(by.items(), key=lambda kv: -kv[1])]})


def price_experiences(s: Session, trip_id: str, option_ids: list[str]) -> Quote:
    for x in option_ids:
        row = s.query(m.SearchOption).filter_by(trip_id=trip_id, option_id=x).first()
        if row is None or row.product != "experience":
            raise ValueError(f"{x} is not an experience found for this trip")
    return build(s, BuildQuoteIn(trip_id=trip_id, items=[{"option_id": x, "travellers": "all"} for x in option_ids]))[0]


def propose_move(s: Session, trip_id: str, quote_id: str, proposed_by: str = "copilot",
                 add_experiences: list[str] | None = None) -> dict[str, Any]:
    """One change: book the chosen option, then cancel what was booked, then move the trip's dates."""
    policy = get_policy()
    trip = s.get(m.Trip, trip_id)
    row = s.get(m.Quote, quote_id)
    if trip is None or row is None or row.trip_id != trip_id or "plan_change" not in row.data:
        raise ValueError(f"{quote_id} is not an option for moving {trip_id}")
    plan = row.data["plan_change"]
    quote = Quote.model_validate({**row.data, "status": "draft"})
    if add_experiences:
        start_day = plan["start"]
        have = {ln.option_id for ln in quote.lines}
        wanted = [x for x in dict.fromkeys(add_experiences) if x not in have]
        extra = price_experiences(s, trip_id, wanted) if wanted else None
        if extra and any(s.query(m.SearchOption).filter_by(trip_id=trip_id, option_id=x).one()
                         .data["service_date"][:10] != start_day for x in wanted):
            raise ValueError("That experience was priced for another date: compare the options again")
        if extra:  # its own quote, so the option on the card keeps its price
            quote = with_lines(quote, extra).model_copy(update={"id": f"q_{uuid.uuid4().hex[:10]}"})
            quote_id = quote.id
            data = {**quote.model_dump(mode="json"), "status": "superseded", "plan_change": plan}
            s.add(m.Quote(id=quote.id, trip_id=trip_id, status="superseded", total_paise=quote.total_paise, data=data))
            s.flush()
    new_ops, deadlines, after = build_ops(s, quote)
    keep = [o for o in new_ops if o.op not in ("ledger.post", "notify")]
    ops: list[dict[str, Any]] = [o.model_dump(exclude={"seq"}) for o in keep]

    costs = cancellation_costs(s, trip_id)
    ops += cancel_ops(s, trip_id, costs, "Client moved the trip: cancel per fare rules")
    start, end = date.fromisoformat(plan["start"]), date.fromisoformat(plan["end"])
    ops.append(dict(op="trip.reschedule", params={"start": plan["start"], "end": plan["end"],
                    "quote_id": quote_id, "option_id": row.id, "label": f"Move the trip to {start:%d} to {end:%d %b} in GroupPilot"},
                    reversible=True))
    ops.append(dict(op="ledger.post", params={"quote_id": quote_id,
                    "label": "Post refunds, new charges and cancellation charges to each payer's ledger"},
                    reversible=True))
    ops.append(dict(op="notify", params={"quote_id": quote_id, "label": "Send travellers their new dates"},
                    reversible=True))

    old = booked_quote(s, trip_id)
    money: list[MoneyLine] = []
    paid: dict[str, int] = defaultdict(int)
    for ln in (old.data["lines"] if old else []):
        paid[ln["payer_id"]] += ln["amount_paise"]
    for payer, amount in paid.items():
        money.append(MoneyLine(payer_id=payer, kind="refund", amount_paise=amount,
                               description=f"Refund of the {trip.data['start_date']} trip"))
    for ln in quote.lines:
        money.append(MoneyLine(payer_id=ln.payer_id, kind="topup" if ln.is_topup else "charge",
                               amount_paise=ln.amount_paise,
                               description=f"{ln.description} ({len(ln.travellers)} travellers)"))
    sponsor = trip.data.get("sponsor_payer_id") or "unassigned"
    if costs["charge_paise"]:
        money.append(MoneyLine(payer_id=sponsor, kind="charge", amount_paise=costs["charge_paise"],
                               description="Cancellation charges for moving the trip (TBO fare rules)"))
    charge = sum(x.amount_paise for x in money if x.kind != "refund")
    refund = sum(x.amount_paise for x in money if x.kind == "refund")
    ttl = int(policy.get("approvals.proposal_ttl_minutes", 120))
    heads = len({t for ln in quote.lines for t in ln.travellers})
    diff = ChangeDiff(
        change_id=f"chg_{uuid.uuid4().hex[:10]}", trip_id=trip_id, base_version=trip.version, kind="move_trip",
        summary=f"Move the trip to {start:%d} to {end:%d %b} at {plan['hotel']} for {heads} travellers",
        before=[f"Booked {date.fromisoformat(trip.data['start_date']):%d} to "
                f"{date.fromisoformat(trip.data['end_date']):%d %b}: {len(costs['lines'])} bookings with TBO"],
        after=[*after, f"Old bookings cancelled with TBO: {inr(costs['charge_paise'])} in charges"],
        ops=[Op(seq=i, **o) for i, o in enumerate(ops, 1)], money=money, total_charge_paise=charge,
        total_refund_paise=refund, deadlines=deadlines, proposed_by=proposed_by,  # type: ignore[arg-type]
        expires_at=_now() + timedelta(minutes=ttl),
    )
    s.add(m.Change(id=diff.change_id, trip_id=trip_id, status="proposed", kind=diff.kind,
                   base_version=diff.base_version, diff=diff.model_dump(mode="json"), diff_sha256=diff_sha256(diff),
                   total_charge_paise=charge, proposed_by=proposed_by))
    audit.record(s, proposed_by, "change.proposed", trip_id=trip_id, change_id=diff.change_id, kind=diff.kind,
                 total_paise=charge, refund_paise=refund)
    s.flush()
    return {"change": diff, "net_paise": _rupees(charge) - _rupees(refund), "cancellation_paise": costs["charge_paise"]}
