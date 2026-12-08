"""Disruption cascade: an airline cancels a flight, GroupPilot proposes one change that puts everyone right.

Fixed rules, no solver (see docs/workstreams/builder-1-safe-write.md, 14 to 15 Dec):
1. Find the trip's air bookings TBO now reports as cancelled by the airline (GetBookingDetails,
   IsAirlineCancelled), and the travellers on them.
2. Ticketed PNRs: raise a full-cancellation change request (CancellationType 2, flight cancelled). It stays
   pending with the airline; TBO refunds without a charge. Held PNRs were already released: nothing to refund.
3. Rebooking: search the same route on the same day for the affected travellers. Keep flights that land by
   the trip's must_arrive_by (outbound only); take the cheapest of those, else the earliest arrival. If the day
   has nothing, try the next day (policy disruption.search_next_day). The other options are listed for the
   agent to pick instead.
4. Hotel nights and transfers stay booked. A same-day rebooking protects them as they are; a next-day one
   keeps the room (the hotel is told about a late arrival) and moves the transfer pickup, both as notes for the
   agent, because neither TBO nor our transfer API offers an amend call.
5. Money: each payer gets back exactly what they paid for the cancelled seats, and pays the new fare. The diff
   shows both, so the net per payer is on screen before approval.

Nothing here writes to TBO. The result is a proposed Change that runs through preview, approval and execute.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..adapters.tbo import get_tbo
from ..contracts.change import ChangeDiff, MoneyLine, Op
from ..core import audit
from ..core import models as m
from ..core.money import inr
from ..core.policy import get_policy
from ..tools import registry
from .token import diff_sha256


class NoDisruption(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def affected_bookings(s: Session, trip_id: str) -> list[tuple[m.Booking, dict[str, Any]]]:
    """Live air bookings on this trip that TBO reports as cancelled by the airline."""
    out = []
    rows = s.query(m.Booking).filter(m.Booking.trip_id == trip_id, m.Booking.product == "air",
                                     m.Booking.status.in_(("ticketed", "held"))).all()
    for b in rows:
        d = get_tbo().air_booking_details(booking_id=b.data["booking_id"])
        it = (d or {}).get("FlightItinerary") or {}
        if it.get("IsAirlineCancelled"):
            out.append((b, it))
    return out


def _paid_by(s: Session, booking: m.Booking) -> dict[tuple[str, str], int]:
    """(payer_id, traveller_id) -> paise paid for this booking's seats, from the quote lines it came from."""
    change = s.get(m.Change, booking.change_id) if booking.change_id else None
    quote_id = next((o["params"].get("quote_id") for o in (change.diff["ops"] if change else [])
                     if o["params"].get("quote_id")), None)
    q = s.get(m.Quote, quote_id) if quote_id else None
    mine = set(booking.data.get("travellers") or [])
    out: dict[tuple[str, str], int] = {}
    for ln in (q.data["lines"] if q else []):
        if ln["option_id"] != booking.data.get("option_id"):
            continue
        each = ln["amount_paise"] // max(1, len(ln["travellers"]))
        for t in ln["travellers"]:
            if t in mine:
                out[(ln["payer_id"], t)] = out.get((ln["payer_id"], t), 0) + each
    return out


def _search(s: Session, trip_id: str, origin: str, dest: str, day: date, pax: int,
            arrive_by: str | None) -> list[dict[str, Any]]:
    ctx = registry.ToolContext(session=s, actor="system", trip_id=trip_id)
    r = registry.call(ctx, "search_flights", {"trip_id": trip_id, "origin": origin, "destination": dest,
                                              "date": day.isoformat(), "pax": pax, "arrive_by": arrive_by})
    if not r.ok:
        return []
    ids = [o["option_id"] for o in r.data["options"]]
    rows = s.query(m.SearchOption).filter(m.SearchOption.trip_id == trip_id, m.SearchOption.option_id.in_(ids))
    return [row.data for row in rows]


def rebooking_options(s: Session, trip: m.Trip, cancelled: dict[str, Any], pax: int) -> list[dict[str, Any]]:
    """Rule 3: same day first (landing in time if outbound), then the next day. Best option first."""
    policy = get_policy()
    data = trip.data
    outbound = cancelled["destination"] == data.get("destination")
    arrive_by = None
    if outbound and data.get("must_arrive_by"):
        mab = datetime.fromisoformat(str(data["must_arrive_by"]))
        if mab.date() == datetime.fromisoformat(str(cancelled["departs_at"])).date():
            arrive_by = mab.strftime("%H:%M")
    day = datetime.fromisoformat(str(cancelled["departs_at"])).date()
    days = [day] + ([day + timedelta(days=1)] if policy.get("disruption.search_next_day", True) else [])
    for i, d in enumerate(days):
        opts = [o for o in _search(s, trip.id, cancelled["origin"], cancelled["destination"], d, pax,
                                   arrive_by if i == 0 else None)
                if o["flight_number"] != cancelled["flight_number"]]
        if opts:
            in_time = sorted(opts, key=lambda o: (o["per_pax_paise"], o["arrives_at"]))
            return in_time[: int(policy.get("disruption.max_options", 3))]
    return []


def propose_rebook(s: Session, trip_id: str, choose: dict[str, str] | None = None,
                   proposed_by: str = "system") -> dict[str, Any]:
    """Build one disruption_rebook change for every cancelled flight on the trip.

    choose: optional {cancelled option_id: replacement option_id} when the agent picked another option.
    Returns {"change": ChangeDiff, "options": {...}} for the tool to show.
    """
    policy = get_policy()
    trip = s.get(m.Trip, trip_id)
    if trip is None:
        raise ValueError(f"No trip {trip_id}")
    hits = affected_bookings(s, trip_id)
    if not hits:
        raise NoDisruption("No flight on this trip has been cancelled by the airline")

    by_option: dict[str, list[tuple[m.Booking, dict[str, Any]]]] = defaultdict(list)
    for b, it in hits:
        by_option[b.data["option_id"]].append((b, it))

    ops: list[dict[str, Any]] = []
    money: list[MoneyLine] = []
    before: list[str] = []
    after: list[str] = []
    shown: dict[str, Any] = {}
    for option_id, group in by_option.items():
        old = s.query(m.SearchOption).filter_by(trip_id=trip_id, option_id=option_id).one().data
        travellers = [t for b, _ in group for t in (b.data.get("travellers") or [])]
        pick_id = (choose or {}).get(option_id)
        picked = s.query(m.SearchOption).filter_by(trip_id=trip_id, option_id=pick_id).one_or_none() if pick_id else None
        if picked is not None and (picked.data["origin"], picked.data["destination"]) != (old["origin"],
                                                                                           old["destination"]):
            raise ValueError(f"{pick_id} is not on {old['origin']}-{old['destination']}")
        # The agent's pick is a listed option from an earlier proposal: reuse it rather than searching again.
        options = [picked.data] if picked is not None else rebooking_options(s, trip, old, len(travellers))
        if not options:
            raise NoDisruption(f"No seats on {old['origin']}-{old['destination']} on the day or the next")
        new = options[0]
        shown[option_id] = {"cancelled": old["flight_number"], "travellers": len(travellers),
                            "picked": new["option_id"],
                            "options": [{"option_id": o["option_id"], "flight": o["flight_number"],
                                         "departs": str(o["departs_at"])[11:16], "arrives": str(o["arrives_at"])[11:16],
                                         "date": str(o["departs_at"])[:10], "per_pax_inr": o["per_pax_paise"] // 100,
                                         "low_cost": o["is_lcc"]} for o in options]}
        flight = f'{new["flight_number"]} {new["origin"]}-{new["destination"]}'
        before.append(f'{len(travellers)} travellers on {old["flight_number"]}, cancelled by the airline')

        # Rule 2: refunds for ticketed PNRs; held ones were released by the airline.
        for b, _it in group:
            if b.status == "ticketed":
                ops.append(dict(op="air.change_request", params={
                    "booking_id": b.id, "tbo_booking_id": b.data["booking_id"], "pnr": b.data["pnr"],
                    "label": f'Ask {old["airline"]} to refund PNR {b.data["pnr"]} (flight cancelled, no charge)'},
                    reversible=False))
                for (payer, traveller), amount in _paid_by(s, b).items():
                    money.append(MoneyLine(payer_id=payer, traveller_id=traveller, kind="refund", amount_paise=amount,
                                           description=f'Refund for {old["flight_number"]}, cancelled by the airline'))

        # Rule 3: the new flight, in PNRs of at most 9, reversible steps first.
        ops.append(dict(op="air.farequote", params={"option_id": new["option_id"], "pax": len(travellers),
                        "label": f"Re-check the fare on {flight} for {len(travellers)}"}, reversible=True))
        payer_of = {t: p for b, _ in group for (p, t) in _paid_by(s, b)}
        chunks = [travellers[i:i + policy.max_pax_per_pnr] for i in range(0, len(travellers), policy.max_pax_per_pnr)]
        for i, chunk in enumerate(chunks, 1):
            p = {"option_id": new["option_id"], "pnr": i, "of": len(chunks), "travellers": chunk}
            label = f"{flight}, PNR {i} of {len(chunks)} ({len(chunk)} seats)"
            if not new["is_lcc"]:
                ops.append(dict(op="air.hold", params={**p, "label": f"Hold {label}"}, reversible=True,
                                compensation="air.release_pnr"))
            ops.append(dict(op="air.ticket", params={**p, "label": f"Ticket {label}"}, reversible=False,
                            expected_paise=new["per_pax_paise"] * len(chunk)))
        for t in travellers:
            money.append(MoneyLine(payer_id=payer_of.get(t, trip.data.get("sponsor_payer_id") or "unassigned"),
                                   traveller_id=t, kind="charge", amount_paise=new["per_pax_paise"],
                                   description=f"New seat on {new['flight_number']}"))
        new_day = datetime.fromisoformat(str(new["departs_at"])).date()
        old_day = datetime.fromisoformat(str(old["departs_at"])).date()
        after.append(f'{len(travellers)} travellers moved to {flight} on {new_day:%d %b}, '
                     f'landing {str(new["arrives_at"])[11:16]}')
        # Rule 4: hotel nights and transfers stay booked.
        if new_day == old_day:
            after.append("Hotel nights and transfers kept as booked (same arrival day)")
        else:
            after.append(f"Hotel kept: tell the hotel about a late arrival on {new_day:%d %b}; "
                         "move the airport transfer pickup to the new arrival")

    ops.append(dict(op="ledger.post", params={"label": "Post refunds and new fares to each payer's ledger"},
                    reversible=True))
    ops.append(dict(op="notify", params={"label": "Tell the affected travellers their new flight"}, reversible=True))
    order = {name: i for i, name in enumerate(policy.execution_order)}
    ops.sort(key=lambda o: order.get(o["op"], len(order)))

    charge = sum(x.amount_paise for x in money if x.kind == "charge")
    refund = sum(x.amount_paise for x in money if x.kind == "refund")
    net: dict[str, int] = defaultdict(int)
    for x in money:
        net[x.payer_id] += x.amount_paise if x.kind == "charge" else -x.amount_paise
    ttl = int(policy.get("approvals.proposal_ttl_minutes", 120))
    diff = ChangeDiff(
        change_id=f"chg_{uuid.uuid4().hex[:10]}", trip_id=trip_id, base_version=trip.version,
        kind="disruption_rebook",
        summary=f"Rebook {sum(v['travellers'] for v in shown.values())} travellers after "
                f"{', '.join(v['cancelled'] for v in shown.values())} was cancelled",
        before=before, after=after, ops=[Op(seq=i, **o) for i, o in enumerate(ops, 1)], money=money,
        total_charge_paise=charge, total_refund_paise=refund, proposed_by=proposed_by,  # type: ignore[arg-type]
        expires_at=_now() + timedelta(minutes=ttl),
    )
    s.add(m.Change(id=diff.change_id, trip_id=trip_id, status="proposed", kind=diff.kind,
                   base_version=diff.base_version, diff=diff.model_dump(mode="json"), diff_sha256=diff_sha256(diff),
                   total_charge_paise=charge, proposed_by=proposed_by))
    audit.record(s, proposed_by, "change.proposed", trip_id=trip_id, change_id=diff.change_id, kind=diff.kind,
                 total_paise=charge, refund_paise=refund)
    s.flush()
    return {"change": diff, "options": shown,
            "net_by_payer": {p: inr(v) if v >= 0 else f"-{inr(-v)}" for p, v in net.items()}}
