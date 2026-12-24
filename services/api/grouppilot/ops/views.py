"""Read models for the web app's screens: the desk overview and a trip's plan, shaped for display.

Read only. Every amount comes from stored quotes, search options and changes (which came from TBO or the mock);
nothing here prices anything.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core import models as m
from ..core.db import get_session
from ..core.policy import get_policy

router = APIRouter(prefix="/views", tags=["views"])

CITY = {"BOM": "Mumbai", "DEL": "Delhi", "BLR": "Bengaluru", "MAA": "Chennai", "HYD": "Hyderabad",
        "CCU": "Kolkata", "PNQ": "Pune", "AMD": "Ahmedabad", "JAI": "Jaipur", "GOI": "Goa", "UDR": "Udaipur",
        "COK": "Kochi"}
ACTIVE_CHANGE = ("proposed", "approved", "executing")
BOOKED = ("booked",)


def _budget_per_head_paise(brief: str | None) -> int | None:
    hit = re.search(r"(\d+(?:\.\d+)?)\s*k\s*(?:a|per)\s*head", brief or "", re.I)
    return int(float(hit.group(1)) * 1000 * 100) if hit else None


def _latest_quote(s: Session, trip_id: str) -> m.Quote | None:
    return (s.query(m.Quote).filter(m.Quote.trip_id == trip_id, m.Quote.status.notin_(("superseded", "option")))
            .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())


def _disrupted(s: Session, trip_id: str) -> list[dict[str, Any]]:
    """Booked flights the airline has cancelled, as TBO reports them. Empty if nothing is booked yet."""
    if not s.query(m.Booking).filter_by(trip_id=trip_id, product="air").count():
        return []
    try:
        from ..safewrite import disruption

        hits = disruption.affected_bookings(s, trip_id)
    except Exception:  # the overview must still load if TBO is slow or down
        return []
    out = []
    for b, _it in hits:
        opt = s.query(m.SearchOption).filter_by(trip_id=trip_id, option_id=b.data.get("option_id")).first()
        o = opt.data if opt else {}
        out.append({"booking_id": b.id, "pnr": b.data.get("pnr"), "flight": o.get("flight_number"),
                    "route": f'{o.get("origin")}-{o.get("destination")}', "date": str(o.get("departs_at", ""))[:10],
                    "travellers": len(b.data.get("travellers") or [])})
    return out


def _stage(trip: m.Trip, quote: m.Quote | None, changes: list[m.Change], disrupted: list[Any]) -> str:
    if trip.status == "cancelled":
        return "cancelled"
    if disrupted and not any(c.status in ACTIVE_CHANGE and "rebook" in c.kind for c in changes):
        return "disrupted"
    if any(c.status in ACTIVE_CHANGE for c in changes):
        return "approve"
    if trip.status in BOOKED or any(c.status == "done" for c in changes):
        return "booked"
    if quote is not None:
        return "quoted"
    return "brief"


NEXT_STEP = {
    "brief": "Plan from the brief",
    "quoted": "Review the quote and book",
    "approve": "Approve the booking",
    "booked": "Watching for disruptions",
    "disrupted": "Rebook the cancelled flight",
    "cancelled": "Refunds from the airlines pending",
}


def _trip_card(s: Session, trip: m.Trip, with_disruptions: bool = True) -> dict[str, Any]:
    d = trip.data
    travellers = s.query(m.Traveller).filter_by(trip_id=trip.id, status="active").all()
    origins: dict[str, int] = {}
    for t in travellers:
        origins[t.origin] = origins.get(t.origin, 0) + 1
    quote = _latest_quote(s, trip.id)
    changes = s.query(m.Change).filter_by(trip_id=trip.id).order_by(m.Change.created_at.desc(), m.Change.id).all()
    disrupted = _disrupted(s, trip.id) if with_disruptions else []
    stage = _stage(trip, quote, changes, disrupted)
    open_change = next((c for c in changes if c.status in ACTIVE_CHANGE), None)
    booked = sum(c.total_charge_paise - int(c.diff.get("total_refund_paise") or 0) for c in changes
                 if c.status == "done")
    agency = s.get(m.Agency, trip.agency_id)
    return {
        "trip_id": trip.id, "name": d["name"], "kind": d.get("kind"), "status": trip.status, "stage": stage,
        "next_step": NEXT_STEP[stage], "version": trip.version,
        "agency": agency.name if agency else None,
        "destination": d.get("destination"), "destination_name": CITY.get(d.get("destination", ""), d.get("destination")),
        "start_date": d.get("start_date"), "end_date": d.get("end_date"), "must_arrive_by": d.get("must_arrive_by"),
        "travellers": len(travellers),
        "origins": [{"code": k, "city": CITY.get(k, k), "count": v} for k, v in sorted(origins.items(), key=lambda x: -x[1])],
        "quote_total_paise": quote.total_paise if quote else None,
        "per_head_paise": quote.data.get("per_head_paise") if quote else None,
        "budget_per_head_paise": _budget_per_head_paise(d.get("brief")),
        "open_change": ({"change_id": open_change.id, "status": open_change.status, "kind": open_change.kind,
                         "summary": open_change.diff.get("summary"), "total_charge_paise": open_change.total_charge_paise,
                         "total_refund_paise": open_change.diff.get("total_refund_paise", 0)} if open_change else None),
        "booked_paise": booked,
        "disruptions": disrupted,
        "changes": [{"change_id": c.id, "status": c.status, "kind": c.kind, "summary": c.diff.get("summary"),
                     "total_charge_paise": c.total_charge_paise, "proposed_by": c.proposed_by,
                     "steps": len(c.diff.get("ops", [])), "at": c.updated_at} for c in changes],
    }


ACTION_LABEL = {
    "copilot.message": "Agent asked the copilot",
    "change.proposed": "Change proposed",
    "change.approved": "Change approved",
    "change.executed": "Booking finished",
    "change.rolled_back": "Booking rolled back",
    "ops.kill_switch": "Kill switch changed",
}


def _activity(s: Session, trip_id: str | None, limit: int) -> list[dict[str, Any]]:
    q = s.query(m.AuditEntry)
    if trip_id:
        q = q.filter_by(trip_id=trip_id)
    out = []
    for a in q.order_by(m.AuditEntry.id.desc()).limit(limit):
        detail = a.detail or {}
        text = detail.get("summary") if isinstance(detail, dict) else None
        label = ACTION_LABEL.get(a.action) or a.action.replace("tool.", "").replace("_", " ").replace(".", " ").capitalize()
        out.append({"at": a.at, "actor": a.actor, "action": a.action, "label": label, "text": text,
                    "trip_id": a.trip_id, "change_id": a.change_id, "ok": detail.get("ok", True) if isinstance(detail, dict) else True})
    return out


@router.get("/overview")
def overview(s: Session = Depends(get_session)) -> dict[str, Any]:
    trips = [_trip_card(s, t) for t in s.query(m.Trip).order_by(m.Trip.id)]
    approvals = [{"trip_id": t["trip_id"], "trip": t["name"], **t["open_change"]} for t in trips
                 if t["open_change"] and t["open_change"]["status"] == "proposed"]
    return {
        "kpis": {
            "trips": len(trips),
            "travellers": sum(t["travellers"] for t in trips),
            "quoted_paise": sum(t["quote_total_paise"] or 0 for t in trips),
            "awaiting_count": len(approvals),
            "awaiting_paise": sum(a["total_charge_paise"] for a in approvals),
            "booked_paise": sum(t["booked_paise"] for t in trips),
            "booked_trips": sum(1 for t in trips if t["booked_paise"] > 0),
            "disruptions": sum(len(t["disruptions"]) for t in trips),
            "watched_pnrs": s.query(m.Booking).filter_by(product="air").count(),
        },
        "trips": trips,
        "approvals": approvals,
        "activity": _activity(s, None, 14),
    }


@router.get("/activity")
def activity(trip_id: str | None = None, limit: int = 60, s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return _activity(s, trip_id, min(limit, 300))


def _opt(s: Session, trip_id: str, option_id: str) -> dict[str, Any]:
    o = s.query(m.SearchOption).filter_by(trip_id=trip_id, option_id=option_id).order_by(m.SearchOption.id.desc()).first()
    return dict(o.data, product=o.product) if o else {"option_id": option_id}


def _same_rooms_together(hotels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rooms added for late joiners show with the group's, if the hotel, room, nightly rate and terms are the same."""
    out: dict[tuple[Any, ...], dict[str, Any]] = {}
    for h in hotels:
        rate = round((h.get("per_room_night_paise") or 0) / 100)  # a bigger booking can round a few paise apart
        key = (h.get("hotel_name"), h.get("room_name"), h.get("cancel_by"), rate)
        if not h.get("hotel_name") or h["topup_paise"]:
            key = (h.get("option_id"), id(h))
        if key not in out:
            out[key] = h
            continue
        for k in ("rooms", "total_paise", "amount_paise", "travellers"):
            out[key][k] = (out[key].get(k) or 0) + (h.get(k) or 0)
    return list(out.values())


@router.get("/trips/{trip_id}/plan")
def plan(trip_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    """The current quote as an itinerary: each origin group's flights out and back, the hotel, the transfers."""
    trip = s.get(m.Trip, trip_id)
    if trip is None:
        raise HTTPException(404, f"No trip {trip_id}")
    card = _trip_card(s, trip)
    quote = _latest_quote(s, trip_id)
    considered = {p: s.query(m.SearchOption).filter_by(trip_id=trip_id, product=p).count()
                  for p in ("air", "hotel", "transfer", "experience")}
    if quote is None:
        return {"trip": card, "quote": None, "groups": [], "hotels": [], "transfers": [], "experiences": [],
                "considered": considered}

    travellers = {t.id: t for t in s.query(m.Traveller).filter_by(trip_id=trip_id)}
    dest = trip.data.get("destination")
    groups: dict[str, dict[str, Any]] = {}
    per_pnr = get_policy().max_pax_per_pnr
    hotels: dict[str, dict[str, Any]] = {}
    transfers: dict[str, dict[str, Any]] = {}
    experiences: dict[str, dict[str, Any]] = {}
    for line in quote.data.get("lines", []):
        o = _opt(s, trip_id, line["option_id"])
        n = len(line.get("travellers") or [])
        amount = line["amount_paise"]
        if line["product"] == "air":
            origin = o.get("origin") if o.get("destination") == dest else o.get("destination")
            if origin is None:
                origin = travellers[line["travellers"][0]].origin if line.get("travellers") else "?"
            g = groups.setdefault(origin, {"origin": origin, "city": CITY.get(origin, origin), "travellers": set(),
                                           "outbound": None, "return": None, "amount_paise": 0})
            leg = "outbound" if o.get("destination") == dest else "return"
            # Late joiners are on the same flight under their own search result: show one flight, everyone on it.
            same = g[leg] and (g[leg]["flight_number"], g[leg]["departs_at"]) == (o.get("flight_number"),
                                                                                  o.get("departs_at"))
            prev = g[leg] if same else None
            g[leg] = {**(prev or o), "pax": (prev["pax"] if prev else 0) + n,
                      "amount_paise": (prev["amount_paise"] if prev else 0) + amount,
                      "pnrs": -(-((prev["pax"] if prev else 0) + n) // per_pnr)}
            g["travellers"].update(line.get("travellers") or [])
            g["amount_paise"] += amount
        elif line["product"] == "hotel":
            h = hotels.setdefault(o.get("option_id", line["option_id"]), {**o, "amount_paise": 0, "travellers": 0,
                                                                         "topup_paise": 0})
            h["amount_paise"] += amount
            if line.get("is_topup"):
                h["topup_paise"] += amount
            else:
                h["travellers"] += n
        else:
            into = transfers if line["product"] == "transfer" else experiences
            t = into.setdefault(o.get("option_id", line["option_id"]), {**o, "amount_paise": 0, "travellers": 0})
            t["amount_paise"] += amount
            t["travellers"] += n
    out_groups = []
    for g in sorted(groups.values(), key=lambda x: -len(x["travellers"])):
        g["count"] = len(g.pop("travellers"))
        out_groups.append(g)
    q = quote.data
    return {
        "trip": card,
        "quote": {k: q.get(k) for k in ("id", "status", "total_paise", "per_head_paise", "markup_pct", "markup_paise",
                                         "supplier_total_paise", "by_payer", "warnings", "created_at")},
        "groups": out_groups,
        "hotels": _same_rooms_together(list(hotels.values())),
        "transfers": sorted(transfers.values(), key=lambda x: str(x.get("service_date"))),
        "experiences": sorted(experiences.values(), key=lambda x: (str(x.get("service_date")), str(x.get("starts")))),
        "considered": considered,
    }


@router.get("/trips/{trip_id}/moves")
def trip_moves(trip_id: str, s: Session = Depends(get_session)) -> dict[str, Any] | None:
    """The open comparison of ways to move a booked trip (plans changed), or null."""
    from ..safewrite.replan import latest_comparison

    return latest_comparison(s, trip_id)
