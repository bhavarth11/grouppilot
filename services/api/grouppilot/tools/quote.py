"""Build a priced, multi-product quote from search options, split by who pays.

Prices come only from saved search options. Each item covers a set of travellers; every traveller's share
goes to a payer by the trip's payer preset (see payer_for). Lines are grouped per item and payer.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from ..contracts.quote import PayerTotal, Quote, QuoteLine
from ..contracts.tools import BuildQuoteIn, GetQuoteIn, ProposeBookingIn
from ..core import models as m
from ..core.money import inr
from ..core.policy import get_policy
from .registry import ToolContext, ToolResult, tool
from .search import get_option

UNASSIGNED = "unassigned"


def payer_for(traveller: dict[str, Any], household: dict[str, Any], trip: dict[str, Any], is_topup: bool) -> str:
    """Who pays this traveller's share of a line.

    1. A traveller marked pays_own always pays from their household's wallet.
    2. each_pays_own: the household's wallet.
    3. sponsor_topup and the line is a top-up: the household's wallet.
    4. Otherwise the sponsor, unless the household is billed to someone else (billed_to).
    """
    preset = trip["payer_preset"]
    own = household.get("payer_id")
    if traveller.get("pays_own") or preset == "each_pays_own" or (is_topup and preset == "sponsor_topup"):
        return own or household.get("billed_to") or trip.get("sponsor_payer_id") or UNASSIGNED
    return household.get("billed_to") or trip.get("sponsor_payer_id") or own or UNASSIGNED


def select_travellers(travellers: list[m.Traveller], spec: str) -> list[m.Traveller]:
    spec = (spec or "all").strip()
    if spec == "all":
        return list(travellers)
    if spec.startswith("origin:"):
        code = spec.split(":", 1)[1].strip().upper()
        return [t for t in travellers if t.origin == code]
    ids = {x.strip() for x in spec.split(",") if x.strip()}
    picked = [t for t in travellers if t.id in ids]
    missing = ids - {t.id for t in picked}
    if missing:
        raise ValueError(f"Unknown traveller ids: {', '.join(sorted(missing))}")
    return picked


def _split(total: int, n: int) -> list[int]:
    """Split paise into n near-equal integer shares that add up exactly."""
    if n <= 0:
        return []
    base, extra = divmod(total, n)
    return [base + (1 if i < extra else 0) for i in range(n)]


def _air_shares(opt: dict[str, Any], people: list[m.Traveller]) -> list[int]:
    adult = int(opt["per_pax_paise"])
    shares = []
    for t in people:
        kind = t.data.get("pax_type", "adult")
        # Child fares quoted at the adult fare until FareQuote reprices them; infants at a flat estimate.
        shares.append(adult if kind != "infant" else get_policy().infant_fare_estimate_paise)
    return shares


def build(s: Session, args: BuildQuoteIn) -> tuple[Quote, dict[str, Any]]:
    trip_row = s.get(m.Trip, args.trip_id)
    if trip_row is None:
        raise ValueError(f"No trip {args.trip_id}")
    trip = trip_row.data
    travellers = s.query(m.Traveller).filter_by(trip_id=args.trip_id, status="active").all()
    households = {h.id: h.data for h in s.query(m.Household).filter_by(trip_id=args.trip_id)}
    payers = {p.id: p.data for p in s.query(m.Payer).filter_by(trip_id=args.trip_id)}
    policy = get_policy()
    must_arrive = datetime.fromisoformat(trip["must_arrive_by"]) if trip.get("must_arrive_by") else None

    warnings: list[str] = []
    lcc: list[str] = []
    split: list[str] = []
    infants_estimated = False
    lines: list[QuoteLine] = []
    covered: dict[str, set[str]] = defaultdict(set)  # "air:out", "air:return", "hotel", "transfer" -> traveller ids
    item_view: list[dict[str, Any]] = []
    factor = 1 + args.markup_pct / 100
    supplier_total = 0

    for item in args.items:
        row = get_option(s, args.trip_id, item.option_id)
        opt, product = row.data, row.product
        people = select_travellers(travellers, item.travellers)
        if not people:
            raise ValueError(f"{item.option_id}: no travellers match '{item.travellers}'")
        key = product
        if product == "air":
            key = "air:out" if opt["destination"] == trip["destination"] else (
                "air:return" if opt["origin"] == trip["destination"] else "air:other")
        twice = [t.data["full_name"] for t in people if t.id in covered[key]] if product not in ("transfer", "experience") else []
        if twice:
            warnings.append(f"{item.option_id}: {len(twice)} travellers already have this {key.replace(':', ' ')} "
                            f"line ({', '.join(twice[:3])}{'…' if len(twice) > 3 else ''}).")

        if product == "air":
            shares = _air_shares(opt, people)
            desc = f'{opt["flight_number"]} {opt["origin"]}-{opt["destination"]} {opt["departs_at"][11:16]}'
            refundable, cancel_by = False, None
            home = opt["destination"] if key == "air:return" else opt["origin"]
            wrong = [t for t in people if t.origin != home]
            if wrong:
                warnings.append(f"{opt['flight_number']} serves {home} but {len(wrong)} of these travellers "
                                f"live elsewhere.")
            if opt["is_lcc"]:
                lcc.append(opt["flight_number"])
            elif opt.get("last_ticket_date"):
                warnings.append(f"{opt['flight_number']} can be held until "
                                f"{datetime.fromisoformat(opt['last_ticket_date']):%d %b %H:%M}.")
            if len(people) > policy.max_pax_per_pnr:
                split.append(f"{opt['flight_number']} ({len(people)} travellers, "
                             f"{math.ceil(len(people) / policy.max_pax_per_pnr)} PNRs)")
            if key == "air:out" and must_arrive and datetime.fromisoformat(opt["arrives_at"]) > must_arrive:
                warnings.append(f"{opt['flight_number']} lands {opt['arrives_at'][11:16]}, after the must-arrive-by "
                                f"time {must_arrive:%H:%M}.")
            infants_estimated = infants_estimated or any(t.data.get("pax_type") == "infant" for t in people)
        elif product == "hotel":
            sleepers = [t for t in people if t.data.get("pax_type") != "infant"]
            equal = _split(int(opt["total_paise"]), len(sleepers))
            by_id = {t.id: equal[i] for i, t in enumerate(sleepers)}
            shares = [by_id.get(t.id, 0) for t in people]
            desc = f'{opt["hotel_name"]}, {opt["rooms"]} x {opt["room_name"]}, {opt["nights"]} nights'
            refundable = bool(opt["refundable"])
            cancel_by = opt.get("cancel_by")
            need = math.ceil(len(sleepers) / 2)
            if opt["rooms"] < need:
                warnings.append(f"{item.option_id}: {opt['rooms']} rooms for {len(sleepers)} guests; at two a room "
                                f"they need {need}.")
            if opt["rooms"] > policy.group_desk_rooms:
                warnings.append(f"{opt['rooms']} rooms at {opt['hotel_name']} is a group booking: it goes to the "
                                f"group desk as a request, and the quote holds until they confirm.")
            if not refundable:
                warnings.append(f"{item.option_id} at {opt['hotel_name']} is non-refundable.")
        elif product == "experience":
            shares = [int(opt["per_pax_paise"])] * len(people)
            desc = f'{opt["name"]} on {datetime.fromisoformat(opt["service_date"]):%d %b}, {opt["starts"]}'
            refundable, cancel_by = True, None
        else:
            riders = [t for t in people if t.data.get("pax_type") != "infant"] or people
            equal = _split(int(opt["total_paise"]), len(riders))
            by_id = {t.id: equal[i] for i, t in enumerate(riders)}
            shares = [by_id.get(t.id, 0) for t in people]
            day = f' on {datetime.fromisoformat(opt["service_date"]):%d %b}' if opt.get("service_date") else ""
            desc = f'{opt["vehicles"]} x {opt["vehicle"]}{day}'
            refundable, cancel_by = True, None

        item_supplier = sum(shares)
        supplier_total += item_supplier
        grouped: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for t, share in zip(people, shares, strict=True):
            hh = households.get(t.household_id, {})
            grouped[payer_for(t.data, hh, trip, item.is_topup)].append((t.id, share))
            covered[key].add(t.id)
        for payer_id, rows in grouped.items():
            lines.append(QuoteLine(
                product=product, option_id=item.option_id, description=desc,
                travellers=[tid for tid, _ in rows], amount_paise=round(sum(a for _, a in rows) * factor),
                payer_id=payer_id, is_topup=item.is_topup, refundable=refundable,
                cancel_by=datetime.fromisoformat(cancel_by) if cancel_by else None,
            ))
        item_view.append({"option_id": item.option_id, "product": product, "description": desc,
                          "travellers": len(people), "supplier_inr": round(item_supplier / 100),
                          "price_inr": round(item_supplier * factor / 100), "is_topup": item.is_topup})

    if lcc:
        warnings.insert(0, f"Low-cost fares can't be held: {', '.join(lcc)}. Their seats are only safe once paid, "
                           "so they are ticketed last.")
    if split:
        warnings.append(f"TBO books at most {policy.max_pax_per_pnr} travellers to a PNR, so these split: "
                        f"{', '.join(split)}. Seats are confirmed at FareQuote.")
    if infants_estimated:
        warnings.append("Infant fares are an estimate until FareQuote.")
    if UNASSIGNED in {ln.payer_id for ln in lines}:
        warnings.append("Some lines have no payer. Set the trip sponsor or the household's payer.")
    active = {t.id for t in travellers}
    for key, label in (("air:out", f"a flight to {trip['destination']}"), ("air:return", "a return flight"),
                       ("hotel", "a hotel")):
        gap = active - covered[key]
        if gap:
            warnings.append(f"{len(gap)} of {len(active)} travellers don't have {label} yet.")

    total = sum(ln.amount_paise for ln in lines)
    by_payer_amt: dict[str, int] = defaultdict(int)
    for ln in lines:
        by_payer_amt[ln.payer_id] += ln.amount_paise
    by_payer = [PayerTotal(payer_id=p, payer_name=payers.get(p, {}).get("name", p), amount_paise=a)
                for p, a in sorted(by_payer_amt.items(), key=lambda kv: -kv[1])]
    heads = len(set().union(*covered.values())) if covered else 0

    quote = Quote(
        id=f"q_{uuid.uuid4().hex[:10]}", trip_id=args.trip_id, lines=lines, supplier_total_paise=supplier_total,
        markup_pct=args.markup_pct, markup_paise=total - supplier_total, total_paise=total,
        per_head_paise=total // heads if heads else 0, by_payer=by_payer, warnings=warnings,
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )
    view = {
        "quote_id": quote.id, "total_inr": round(total / 100), "per_head_inr": round(quote.per_head_paise / 100),
        "supplier_total_inr": round(supplier_total / 100), "markup_pct": args.markup_pct, "items": item_view,
        "by_payer": [{"payer": b.payer_name, "inr": round(b.amount_paise / 100)} for b in by_payer],
        "warnings": warnings,
    }
    return quote, view


def save(s: Session, quote: Quote) -> None:
    for old in s.query(m.Quote).filter_by(trip_id=quote.trip_id, status="draft"):
        old.status = "superseded"
        old.data = {**old.data, "status": "superseded"}
    s.add(m.Quote(id=quote.id, trip_id=quote.trip_id, status=quote.status, total_paise=quote.total_paise,
                  data=quote.model_dump(mode="json")))
    trip = s.get(m.Trip, quote.trip_id)
    if trip is not None and trip.status == "planning":
        trip.status = "quoted"
    s.flush()


@tool("build_quote", "Price a quote from search options. Each item is an option_id plus which travellers it "
      'covers ("all", "origin:BOM", or traveller ids). Mark is_topup for extras the travellers pay themselves '
      "under sponsor_topup. Returns the total, per-head price, who pays what, and warnings to tell the agent "
      "about. Replaces the trip's previous draft quote.", "read", BuildQuoteIn)
def build_quote(ctx: ToolContext, args: BuildQuoteIn) -> ToolResult:
    quote, view = build(ctx.session, args)
    save(ctx.session, quote)
    payers = ", ".join(f'{b["payer"]} {inr(b["inr"] * 100)}' for b in view["by_payer"][:3])
    return ToolResult(view, f"Built quote {quote.id}: {inr(quote.total_paise)} total, "
                            f"{inr(quote.per_head_paise)} a head ({payers})")


@tool("get_quote", "Read a saved quote with every line, who pays it, and its warnings.", "read", GetQuoteIn)
def get_quote(ctx: ToolContext, args: GetQuoteIn) -> ToolResult:
    row = ctx.session.get(m.Quote, args.quote_id)
    if row is None:
        raise ValueError(f"No quote {args.quote_id}")
    return ToolResult(row.data, f"Read quote {row.id}: {inr(row.total_paise)}")


@tool("propose_booking", "Turn a quote into a proposed booking change. Nothing is booked: the agent sees a preview "
      "of every step, the exact charge and the deadlines, and approves it in GroupPilot. Tell the agent it is "
      "waiting for their approval.", "propose", ProposeBookingIn)
def propose_booking(ctx: ToolContext, args: ProposeBookingIn) -> ToolResult:
    from ..safewrite.propose import propose_from_quote

    proposer = ctx.actor if ctx.actor in ("copilot", "agent", "bot") else "system"
    change = propose_from_quote(ctx.session, args.quote_id, proposed_by=proposer)
    return ToolResult(
        {"change_id": change.change_id, "summary": change.summary, "total_charge_inr": round(change.total_charge_paise / 100),
         "steps": [f"{o.seq}. {o.params.get('label', o.op)}" + ("" if o.reversible else " (can't be undone)")
                   for o in change.ops],
         "deadlines": [f"{d.what}: {d.at:%d %b %H:%M}" for d in change.deadlines],
         "status": "proposed: waiting for the agent's approval in GroupPilot"},
        f"Proposed booking {change.change_id} for {inr(change.total_charge_paise)}; waiting for approval",
    )
