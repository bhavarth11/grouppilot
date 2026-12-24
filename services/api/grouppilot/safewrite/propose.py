"""Turn a quote into a proposed Change: ordered ops, money lines, deadlines. Nothing touches TBO here.

Ops follow policy execution.order: reversible steps first (prebook, fare check, holds, refundable bookings),
pay-now steps last (LCC ticketing), so a late failure can roll back cheaply.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..contracts.change import ChangeDiff, Deadline, MoneyLine, Op, Proposer
from ..contracts.quote import Quote
from ..core import audit
from ..core import models as m
from ..core.policy import get_policy
from .token import diff_sha256


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _chunks(xs: list[str], n: int) -> list[list[str]]:
    return [xs[i:i + n] for i in range(0, len(xs), n)]


def pnr_groups(s: Session, traveller_ids: list[str], max_seats: int) -> list[list[str]]:
    """Split travellers into PNRs of at most `max_seats` seated passengers. Infants take no seat (TBO's 9 counts
    adults and children) and always ride on the same PNR as the adult they are linked to."""
    rows = {t.id: t.data for t in s.query(m.Traveller).filter(m.Traveller.id.in_(traveller_ids))}
    infants_of: dict[str, list[str]] = defaultdict(list)
    seated: list[str] = []
    for tid in traveller_ids:
        d = rows.get(tid, {})
        if d.get("pax_type") == "infant" and d.get("linked_adult_id") in traveller_ids:
            infants_of[d["linked_adult_id"]].append(tid)
        else:
            seated.append(tid)
    return [[x for tid in chunk for x in [tid, *infants_of.get(tid, [])]] for chunk in _chunks(seated, max_seats)]


def build_ops(s: Session, quote: Quote) -> tuple[list[Op], list[Deadline], list[str]]:
    policy = get_policy()
    by_option: dict[str, dict[str, Any]] = defaultdict(lambda: {"travellers": [], "amount": 0, "product": None})
    for ln in quote.lines:
        g = by_option[ln.option_id]
        g["travellers"] += ln.travellers
        g["amount"] += ln.amount_paise
        g["product"] = ln.product
        g["description"] = ln.description
    ops: list[dict[str, Any]] = []
    deadlines: list[Deadline] = []
    after: list[str] = []
    for option_id, g in by_option.items():
        row = s.query(m.SearchOption).filter_by(trip_id=quote.trip_id, option_id=option_id).one()
        opt = row.data
        base = {"option_id": option_id}
        if g["product"] == "hotel":
            rooms = f'{opt["rooms"]} room{"" if opt["rooms"] == 1 else "s"}'
            name = f'{rooms} at {opt["hotel_name"]}'
            if opt["rooms"] > policy.group_desk_rooms:
                ops.append(dict(op="group_desk.request", params={**base, "rooms": opt["rooms"],
                                "label": f"Ask the group desk for {name}"}, reversible=True,
                                expected_paise=g["amount"]))
                after.append(f'{name} requested from the group desk')
            else:
                ops.append(dict(op="hotel.prebook", params={**base, "label": f"Re-check the price of {name}"},
                                reversible=True, expected_paise=opt["total_paise"]))
                ops.append(dict(op="hotel.book", params={**base, "label": f"Book {name}"},
                                reversible=bool(opt["refundable"]),
                                compensation="hotel.cancel" if opt["refundable"] else None,
                                expected_paise=opt["total_paise"]))
                after.append(f'{rooms} booked at {opt["hotel_name"]}')
            if opt.get("cancel_by"):
                deadlines.append(Deadline(what=f'Free cancellation at {opt["hotel_name"]}',
                                          at=datetime.fromisoformat(opt["cancel_by"])))
        elif g["product"] == "air":
            pnrs = pnr_groups(s, g["travellers"], policy.max_pax_per_pnr)
            flight = f'{opt["flight_number"]} {opt["origin"]}-{opt["destination"]}'
            ops.append(dict(op="air.farequote", params={**base, "pax": len(g["travellers"]),
                            "label": f"Re-check the fare on {flight} for {len(g['travellers'])}"},
                            reversible=True, expected_paise=0))
            for i, chunk in enumerate(pnrs, 1):
                p = {**base, "pnr": i, "of": len(pnrs), "travellers": chunk}
                pnr = f"{flight}, PNR {i} of {len(pnrs)} ({len(chunk)} travellers)"
                if not opt["is_lcc"]:
                    ops.append(dict(op="air.hold", params={**p, "label": f"Hold {pnr}"}, reversible=True,
                                    compensation="air.release_pnr"))
                ops.append(dict(op="air.ticket", params={**p, "label": f"Ticket {pnr}"}, reversible=False))
            kind = "ticketed once paid (low-cost, can't hold)" if opt["is_lcc"] else "held, then ticketed"
            after.append(f'{len(g["travellers"])} seats on {opt["flight_number"]} in {len(pnrs)} PNR{"" if len(pnrs) == 1 else "s"}, {kind}')
            if opt.get("last_ticket_date"):
                deadlines.append(Deadline(what=f'Ticket {opt["flight_number"]} by',
                                          at=datetime.fromisoformat(opt["last_ticket_date"])))
        elif g["product"] == "experience":
            people = sorted(set(g["travellers"]))
            ops.append(dict(op="experience.book", params={**base, "travellers": people,
                            "label": f'Book {g["description"]} for {len(people)}'}, reversible=True,
                            compensation="experience.cancel", expected_paise=opt["per_pax_paise"] * len(people)))
            after.append(f'{g["description"]} for {len(people)}')
        else:
            ops.append(dict(op="transfer.book", params={**base, "label": f'Book {g["description"]}'},
                            reversible=True, compensation="transfer.cancel", expected_paise=opt["total_paise"]))
            after.append(f'{opt["vehicles"]} x {opt["vehicle"]} booked')
    ops.append(dict(op="ledger.post", params={"quote_id": quote.id, "label": "Post each payer's charges to the ledger"},
                    reversible=True))
    ops.append(dict(op="notify", params={"quote_id": quote.id, "label": "Send travellers their trip page link"},
                    reversible=True))
    order = {name: i for i, name in enumerate(policy.execution_order)}
    ops.sort(key=lambda o: order.get(o["op"], len(order)))  # stable: keeps PNR order within an op
    return [Op(seq=i, **o) for i, o in enumerate(ops, 1)], sorted(deadlines, key=lambda d: d.at), after


def propose_from_quote(s: Session, quote_id: str, proposed_by: Proposer = "copilot") -> ChangeDiff:
    row = s.get(m.Quote, quote_id)
    if row is None:
        raise ValueError(f"No quote {quote_id}")
    quote = Quote.model_validate(row.data)
    trip = s.get(m.Trip, quote.trip_id)
    assert trip is not None
    ops, deadlines, after = build_ops(s, quote)
    money = [MoneyLine(payer_id=ln.payer_id, kind="topup" if ln.is_topup else "charge", amount_paise=ln.amount_paise,
                       description=f"{ln.description} ({len(ln.travellers)} travellers)") for ln in quote.lines]
    heads = len({t for ln in quote.lines for t in ln.travellers})
    ttl = int(get_policy().get("approvals.proposal_ttl_minutes", 120))
    diff = ChangeDiff(
        change_id=f"chg_{uuid.uuid4().hex[:10]}", trip_id=quote.trip_id, base_version=trip.version,
        kind="book_quote", summary=f"Book quote {quote.id} for {heads} travellers",
        before=[f"Trip {trip.status}; nothing booked for this quote"], after=after, ops=ops, money=money,
        total_charge_paise=quote.total_paise, total_refund_paise=0, deadlines=deadlines,
        proposed_by=proposed_by, expires_at=_now() + timedelta(minutes=ttl),
    )
    s.add(m.Change(id=diff.change_id, trip_id=diff.trip_id, status="proposed", kind=diff.kind,
                   base_version=diff.base_version, diff=diff.model_dump(mode="json"), diff_sha256=diff_sha256(diff),
                   total_charge_paise=diff.total_charge_paise, proposed_by=proposed_by))
    audit.record(s, proposed_by, "change.proposed", trip_id=diff.trip_id, change_id=diff.change_id,
                 total_paise=diff.total_charge_paise)
    s.flush()
    return diff
