"""Smaller changes to a booked trip: people drop out, the client cancels everything, adds an experience, or a name
is wrong.

Like ``replan`` (moving the whole trip), each one asks TBO what it costs today and ends as one proposed change that
an agent approves. TBO has no amend call, so:

- **Drop-outs**: a partial cancellation per ticket (SendChangeRequest, RequestType 2). If fewer rooms are needed and
  the hotel is still free to cancel, the smaller booking is made first and the old one cancelled after.
- **Full cancellation**: every ticket, room and transfer is cancelled by the rules it was sold with.
- **Name correction**: a reissue request on the traveller's ticket (RequestType 3). The airline decides it and any fee.

Money: people get back what they paid less what is still booked for them. Cancellation charges fall on whoever pays
for the traveller who left, or on the trip's sponsor when the whole trip is cancelled. Nothing here writes to TBO.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..adapters.tbo import get_tbo
from ..contracts.change import ChangeDiff, Deadline, MoneyLine, Op
from ..contracts.quote import PayerTotal, Quote
from ..core import audit
from ..core import models as m
from ..core.money import inr
from ..core.policy import get_policy
from ..tools import registry
from ..tools.quote import BuildQuoteIn, build, payer_for
from .propose import build_ops
from .replan import (
    NothingBooked,
    _inner,
    _now,
    _paise,
    _rupees,
    booked_quote,
    cancel_ops,
    cancellation_costs,
    live_bookings,
    live_tickets,
    price_experiences,
    with_lines,
)
from .token import diff_sha256


def _trip(s: Session, trip_id: str) -> m.Trip:
    trip = s.get(m.Trip, trip_id)
    if trip is None:
        raise ValueError(f"No trip {trip_id}")
    if not live_bookings(s, trip_id):
        raise NothingBooked("Nothing is booked on this trip, so there is nothing to change with TBO")
    return trip


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _paid_by_payer(q: m.Quote | None) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for ln in (q.data["lines"] if q else []):
        out[ln["payer_id"]] += ln["amount_paise"]
    return out


def _save(s: Session, trip: m.Trip, kind: str, summary: str, before: list[str], after: list[str],
          ops: list[dict[str, Any]], money: list[MoneyLine], deadlines: list[Deadline],
          proposed_by: str) -> ChangeDiff:
    charge = sum(x.amount_paise for x in money if x.kind != "refund")
    refund = sum(x.amount_paise for x in money if x.kind == "refund")
    ttl = int(get_policy().get("approvals.proposal_ttl_minutes", 120))
    diff = ChangeDiff(
        change_id=f"chg_{uuid.uuid4().hex[:10]}", trip_id=trip.id, base_version=trip.version,
        kind=kind, summary=summary, before=before, after=after,  # type: ignore[arg-type]
        ops=[Op(seq=i, **o) for i, o in enumerate(ops, 1)], money=money, total_charge_paise=charge,
        total_refund_paise=refund, deadlines=deadlines, proposed_by=proposed_by,  # type: ignore[arg-type]
        expires_at=_now() + timedelta(minutes=ttl),
    )
    s.add(m.Change(id=diff.change_id, trip_id=trip.id, status="proposed", kind=kind, base_version=trip.version,
                   diff=diff.model_dump(mode="json"), diff_sha256=diff_sha256(diff), total_charge_paise=charge,
                   proposed_by=proposed_by))
    audit.record(s, proposed_by, "change.proposed", trip_id=trip.id, change_id=diff.change_id, kind=kind,
                 total_paise=charge, refund_paise=refund)
    s.flush()
    return diff


# --- the client cancels the whole trip ------------------------------------------------------------------

def propose_cancel_trip(s: Session, trip_id: str, proposed_by: str = "copilot") -> dict[str, Any]:
    trip = _trip(s, trip_id)
    costs = cancellation_costs(s, trip_id)
    ops = cancel_ops(s, trip_id, costs, "Client cancelled the trip: cancel per fare rules")
    ops += [dict(op="trip.update", params={"cancel": True, "label": "Close the trip in GroupPilot"}, reversible=True),
            dict(op="ledger.post", params={"label": "Post refunds and cancellation charges to each payer's ledger"},
                 reversible=True),
            dict(op="notify", params={"label": "Tell travellers the trip is cancelled"}, reversible=True)]
    paid = _paid_by_payer(booked_quote(s, trip_id))
    money = [MoneyLine(payer_id=p, kind="refund", amount_paise=a, description="Refund of the cancelled trip")
             for p, a in paid.items()]
    if costs["charge_paise"]:
        money.append(MoneyLine(payer_id=trip.data.get("sponsor_payer_id") or "unassigned", kind="charge",
                               amount_paise=costs["charge_paise"],
                               description="Cancellation charges (TBO fare rules and hotel policy)"))
    start, end = date.fromisoformat(trip.data["start_date"]), date.fromisoformat(trip.data["end_date"])
    n = len(costs["lines"])
    diff = _save(s, trip, "cancel_trip", f"Cancel the {start:%d} to {end:%d %b} trip and its {n} bookings",
                 [f"{x['what']}, {inr(x['paid_paise'])}" for x in costs["lines"]],
                 [f"All {n} bookings cancelled with TBO: {inr(costs['charge_paise'])} in charges"],
                 ops, money, [], proposed_by)
    return {"change": diff, "costs": costs, "paid_paise": sum(paid.values()),
            "net_paise": _rupees(diff.total_charge_paise) - _rupees(diff.total_refund_paise)}


# --- some people drop out -------------------------------------------------------------------------------

def propose_drop(s: Session, trip_id: str, traveller_ids: list[str], proposed_by: str = "copilot") -> dict[str, Any]:
    trip = _trip(s, trip_id)
    old = booked_quote(s, trip_id)
    if old is None:
        raise ValueError("This trip has no booked quote to change")
    people = s.query(m.Traveller).filter_by(trip_id=trip_id, status="active").order_by(m.Traveller.id).all()
    by_id = {t.id: t for t in people}
    unknown = [x for x in traveller_ids if x not in by_id]
    if unknown:
        raise ValueError(f"Not travelling on this trip: {', '.join(unknown)}")
    leaving = list(dict.fromkeys(traveller_ids))
    if len(leaving) >= len(people):
        raise ValueError("That is everyone: cancel the whole trip instead")
    stranded = [t.data["full_name"] for t in people if t.id not in leaving
                and t.data.get("linked_adult_id") in leaving]
    if stranded:
        raise ValueError(f"{', '.join(stranded)} travels on a leaving adult's ticket: include them too")
    names = _and([by_id[x].data["full_name"] for x in leaving])

    # 1. Their tickets: a partial cancellation on every PNR they are on, priced by TBO.
    tbo = get_tbo()
    cancels: list[dict[str, Any]] = []
    charge_by_payer: dict[str, int] = defaultdict(int)
    households = {h.id: h.data for h in s.query(m.Household).filter_by(trip_id=trip_id)}
    air_charge = 0
    seats = 0
    for b in live_bookings(s, trip_id):
        gone = [x for x in b.data.get("travellers") or [] if x in leaving] if b.product == "air" else []
        if not gone:
            continue
        tickets = live_tickets(b)
        fee = 0
        for x in gone:
            r = _inner(tbo.air_cancellation_charges(b.data["booking_id"], 2, [tickets[x]]))
            c = _paise(r.get("CancellationCharge"))
            fee += c
            charge_by_payer[payer_for(by_id[x].data, households.get(by_id[x].household_id, {}), trip.data, False)] += c
        air_charge += fee
        seats += len(gone)
        who = _and([by_id[x].data["full_name"] for x in gone])
        cancels.append(dict(op="air.change_request", params={
            "booking_id": b.id, "tbo_booking_id": b.data["booking_id"], "pnr": b.data["pnr"], "request_type": 2,
            "cancellation_type": 3, "ticket_ids": [tickets[x] for x in gone], "keep_status": True,
            "remarks": "Traveller dropped out: cancel these tickets per fare rules",
            "label": f"Cancel {who} on {b.data.get('flight')} PNR {b.data.get('pnr')} ({inr(fee)} charge)"},
            reversible=False, expected_paise=fee))

    # 2. Rooms: a smaller booking at the same hotel, if today's can still be cancelled free.
    rooms_note, swap, hotel_cancel = _fewer_rooms(s, trip, old, people, leaving)

    # 3. The bill for everyone who still travels: same flights and vehicles, their share of the rooms.
    items: list[dict[str, Any]] = []
    for option_id, topup in dict.fromkeys((ln["option_id"], ln.get("is_topup", False)) for ln in old.data["lines"]):
        stay = [t for ln in old.data["lines"] if ln["option_id"] == option_id and ln.get("is_topup", False) == topup
                for t in ln["travellers"] if t not in leaving]
        if stay:
            items.append({"option_id": swap.get(option_id, option_id), "travellers": ",".join(stay),
                          "is_topup": topup})
    for x in leaving:
        by_id[x].status = "dropped"
    try:
        quote, _view = build(s, BuildQuoteIn(trip_id=trip_id, items=items,
                                             markup_pct=old.data.get("markup_pct", 8)))
    finally:
        for x in leaving:
            by_id[x].status = "active"
    quote = _keep_shared_bills(quote, old, set(leaving))
    s.add(m.Quote(id=quote.id, trip_id=trip_id, status="superseded", total_paise=quote.total_paise,
                  data={**quote.model_dump(mode="json"), "status": "superseded"}))  # accepted when the change runs
    s.flush()

    new_hotel = [ln for ln in quote.lines if ln.option_id in swap.values()]
    ops: list[dict[str, Any]] = []
    deadlines: list[Deadline] = []
    if new_hotel:
        book, deadlines, _after = build_ops(s, Quote.model_validate({**quote.model_dump(mode="json"),
                                                                     "lines": [x.model_dump(mode="json")
                                                                               for x in new_hotel]}))
        ops = [o.model_dump(exclude={"seq"}) for o in book if o.op not in ("ledger.post", "notify")]
        for o in ops:
            o["params"]["quote_id"] = quote.id
    ops += cancels + hotel_cancel
    ops += [dict(op="trip.update", params={"drop": leaving, "quote_id": quote.id,
                 "label": f"Take {names} off the trip in GroupPilot"}, reversible=True),
            dict(op="ledger.post", params={"quote_id": quote.id,
                 "label": "Post each payer's refund and the cancellation charges"}, reversible=True),
            dict(op="notify", params={"quote_id": quote.id, "label": "Confirm the cancellation to those leaving"},
                 reversible=True)]

    before, after = _paid_by_payer(old), defaultdict(int)
    for ln in quote.lines:
        after[ln.payer_id] += ln.amount_paise
    money: list[MoneyLine] = []
    for p in sorted(set(before) | set(after)):
        d = after[p] - before[p] if p in after else -before[p]
        if d < 0:
            money.append(MoneyLine(payer_id=p, kind="refund", amount_paise=-d,
                                   description=f"Refund after {len(leaving)} dropped out"))
        elif d > 0:
            money.append(MoneyLine(payer_id=p, kind="charge", amount_paise=d,
                                   description="Difference on the new rooms"))
    for p, c in charge_by_payer.items():
        if c:
            money.append(MoneyLine(payer_id=p, kind="charge", amount_paise=c,
                                   description="Airline cancellation charges (TBO fare rules)"))
    one = len(leaving) == 1
    diff = _save(s, trip, "remove_traveller", f"Take {names} off the trip",
                 [f"{len(people)} travellers", *([rooms_note["before"]] if rooms_note and swap else [])],
                 [f"{len(people) - len(leaving)} travellers; {seats} tickets cancelled, "
                  f"{inr(air_charge)} in airline charges", *([rooms_note["after"]] if rooms_note else [])],
                 ops, money, deadlines, proposed_by)
    return {"change": diff, "names": names, "one": one, "seats": seats, "air_charge_paise": air_charge,
            "rooms": rooms_note, "heads": len(people) - len(leaving), "new_total_paise": quote.total_paise,
            "old_total_paise": old.total_paise,
            "net_paise": _rupees(diff.total_charge_paise) - _rupees(diff.total_refund_paise)}


def _keep_shared_bills(quote: Quote, old: m.Quote, leaving: set[str]) -> Quote:
    """Rooms and vehicles that stay booked cost the same with fewer people. Nobody still travelling pays more because
    someone left: the share of whoever left stays with their own payer."""
    was = Quote.model_validate(old.data)
    kept = {ln.option_id for ln in was.lines if ln.product != "air"} & {ln.option_id for ln in quote.lines}
    lines = [ln for ln in quote.lines if ln.option_id not in kept]
    lines += [ln.model_copy(update={"travellers": [t for t in ln.travellers if t not in leaving]})
              for ln in was.lines if ln.option_id in kept]
    total = sum(ln.amount_paise for ln in lines)
    by: dict[str, int] = defaultdict(int)
    for ln in lines:
        by[ln.payer_id] += ln.amount_paise
    names = {b.payer_id: b.payer_name for b in [*was.by_payer, *quote.by_payer]}
    heads = len({t for ln in lines for t in ln.travellers})
    return quote.model_copy(update={
        "lines": lines, "total_paise": total, "markup_paise": total - quote.supplier_total_paise,
        "per_head_paise": total // max(1, heads),
        "by_payer": [PayerTotal(payer_id=p, payer_name=names.get(p, p), amount_paise=a)
                     for p, a in sorted(by.items(), key=lambda kv: -kv[1])]})


def _fewer_rooms(s: Session, trip: m.Trip, old: m.Quote, people: list[m.Traveller], leaving: list[str]
                 ) -> tuple[dict[str, str] | None, dict[str, str], list[dict[str, Any]]]:
    """If the group needs fewer rooms and the hotel is still free to cancel, find the smaller booking.
    Returns (what to tell the agent, {old option: new option}, the cancel op for the old rooms)."""
    hotels = [b for b in live_bookings(s, trip.id) if b.product == "hotel" and b.data.get("confirmation")]
    if len(hotels) != 1:
        return None, {}, []  # rooms spread over several hotels: the agent decides who moves
    b = hotels[0]
    sleepers = {t.id for t in people if t.data.get("pax_type") != "infant"}
    here = {t for ln in old.data["lines"] if ln["option_id"] == b.data["option_id"] for t in ln["travellers"]}
    have = int(b.data["rooms"])
    need = have - (math.ceil(len(here & sleepers) / 2) - math.ceil(len((here & sleepers) - set(leaving)) / 2))
    if need >= have or need < 1:
        return None, {}, []
    line = next(x for x in cancellation_costs(s, trip.id)["lines"] if x["booking_id"] == b.id)
    if line["charge_paise"]:
        return ({"before": f"{have} rooms at {b.data['hotel']}",
                 "after": f"{have} rooms kept: cancelling now would cost {inr(line['charge_paise'])}"}, {}, [])
    opt = s.query(m.SearchOption).filter_by(trip_id=trip.id, option_id=b.data["option_id"]).one().data
    ctx = registry.ToolContext(session=s, actor="copilot", trip_id=trip.id)
    r = registry.call(ctx, "search_hotels", {
        "trip_id": trip.id, "city_code": trip.data["destination_city_code"], "check_in": trip.data["start_date"],
        "check_out": trip.data["end_date"], "rooms": need})
    found = [h for h in (r.data["options"] if r.ok else []) if h["hotel"] == b.data["hotel"] and h["refundable"]]
    same_room = [h for h in found if h["room"] == opt.get("room_name")] or found
    if not same_room:
        return ({"before": f"{have} rooms at {b.data['hotel']}",
                 "after": f"{have} rooms kept: the hotel has no {need} more to sell while we hold these"}, {}, [])
    h = min(same_room, key=lambda o: o["total_inr"])
    note = {"before": f"{have} rooms at {b.data['hotel']}", "after": f"{need} rooms at {b.data['hotel']}"}
    cancel = dict(op="hotel.cancel", params={
        "booking_id": b.id, "confirmation": b.data["confirmation"],
        "label": f"Cancel the {have}-room booking at {b.data['hotel']} (no charge)"}, reversible=False,
        expected_paise=0)
    return note, {b.data["option_id"]: h["option_id"]}, [cancel]


# --- something to do ------------------------------------------------------------------------------------

def propose_experience(s: Session, trip_id: str, option_ids: list[str], proposed_by: str = "copilot") -> dict[str, Any]:
    """Add experiences for everyone to a booked trip. Payers are the same as for the rest of the trip."""
    trip = _trip(s, trip_id)
    old = booked_quote(s, trip_id)
    if old is None:
        raise ValueError("This trip has no booked quote to add to")
    extra = price_experiences(s, trip_id, list(dict.fromkeys(option_ids)))
    quote = with_lines(Quote.model_validate({**old.data, "status": "draft"}), extra).model_copy(
        update={"id": f"q_{uuid.uuid4().hex[:10]}"})
    s.add(m.Quote(id=quote.id, trip_id=trip_id, status="superseded", total_paise=quote.total_paise,
                  data={**quote.model_dump(mode="json"), "status": "superseded"}))  # accepted when the change runs
    s.flush()
    book, deadlines, after = build_ops(s, extra)
    ops = [o.model_dump(exclude={"seq"}) for o in book if o.op not in ("ledger.post", "notify")]
    names = _and([ln.description for ln in {x.option_id: x for x in extra.lines}.values()])
    ops += [dict(op="trip.update", params={"quote_id": quote.id, "label": "Add it to the trip's plan"}, reversible=True),
            dict(op="ledger.post", params={"quote_id": quote.id, "label": "Post each payer's share to the ledger"},
                 reversible=True),
            dict(op="notify", params={"quote_id": quote.id, "label": "Send travellers the updated plan"},
                 reversible=True)]
    money = [MoneyLine(payer_id=ln.payer_id, kind="charge", amount_paise=ln.amount_paise,
                       description=f"{ln.description} ({len(ln.travellers)} travellers)") for ln in extra.lines]
    diff = _save(s, trip, "add_experience", f"Add {names}", [], after, ops, money, deadlines, proposed_by)
    return {"change": diff, "names": names, "total_paise": extra.total_paise, "per_head_paise": extra.per_head_paise,
            "new_total_paise": quote.total_paise, "new_per_head_paise": quote.per_head_paise,
            "net_paise": _rupees(diff.total_charge_paise)}


# --- a name is wrong ------------------------------------------------------------------------------------

def propose_name_correction(s: Session, trip_id: str, traveller_id: str, new_name: str,
                            proposed_by: str = "copilot") -> dict[str, Any]:
    trip = _trip(s, trip_id)
    t = s.get(m.Traveller, traveller_id)
    new_name = " ".join(new_name.split())
    if t is None or t.trip_id != trip_id or t.status != "active":
        raise ValueError(f"{traveller_id} is not travelling on this trip")
    old_name = t.data["full_name"]
    if len(new_name.split()) < 2:
        raise ValueError("The airline needs a first and a last name, as on the ID")
    if new_name == old_name:
        raise ValueError(f"The booking already says {old_name}")
    ops: list[dict[str, Any]] = []
    for b in live_bookings(s, trip_id):
        if b.product != "air" or traveller_id not in (b.data.get("travellers") or []):
            continue
        ops.append(dict(op="air.change_request", params={
            "booking_id": b.id, "tbo_booking_id": b.data["booking_id"], "pnr": b.data["pnr"], "request_type": 3,
            "cancellation_type": 0, "ticket_ids": [live_tickets(b)[traveller_id]], "keep_status": True,
            "remarks": f"Name correction: {old_name} to {new_name}, as on ID",
            "label": f"Ask the airline to reissue {b.data.get('flight')} PNR {b.data.get('pnr')} as {new_name}"},
            reversible=False))
    if not ops:
        raise ValueError(f"{old_name} has no live ticket on this trip")
    tickets = len(ops)
    ops += [dict(op="trip.update", params={"rename": {traveller_id: new_name},
                 "label": f"Correct {old_name} to {new_name} in GroupPilot"}, reversible=True),
            dict(op="notify", params={"label": f"Send the hotel and driver the corrected name, {new_name}"},
                 reversible=True)]
    diff = _save(s, trip, "modify", f"Correct {old_name}'s name to {new_name}",
                 [f"{tickets} tickets in the name {old_name}"],
                 [f"{tickets} reissue requests with the airline for {new_name}"], ops, [], [], proposed_by)
    return {"change": diff, "old_name": old_name, "new_name": new_name, "tickets": tickets, "net_paise": 0}
