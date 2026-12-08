"""Scripted copilot: the same tools in a fixed order, no model. Used when no API key is set, in tests, and as
the demo's safety net. It shows exactly the same steps on screen as the live copilot."""

from __future__ import annotations

import math
import re
from typing import Any

from sqlalchemy.orm import Session

from ..core import models as m
from ..core.money import inr
from ..tools import registry

BOOK_WORDS = re.compile(r"\b(book|propose|go ahead|confirm)\b", re.I)


def _call(ctx: registry.ToolContext, on_step: Any, name: str, **args: Any) -> registry.ToolResult:
    r = registry.call(ctx, name, args)
    on_step(name, r.summary, r.ok)
    if not r.ok:
        raise RuntimeError(r.summary)
    return r


RETURN_AFTER = "12:00"  # check-out day: fly home after the last session
HOLD_PREMIUM = 1.15  # for groups, a fare that can be held is worth up to 15% more than one that can't


def _pick_flight(options: list[dict[str, Any]]) -> dict[str, Any]:
    cheapest = min(options, key=lambda o: (o["per_pax_inr"], o["arrives"]))
    holdable = [o for o in options if o["can_hold"] and o["per_pax_inr"] <= cheapest["per_pax_inr"] * HOLD_PREMIUM]
    return min(holdable, key=lambda o: o["per_pax_inr"]) if holdable else cheapest


def _budget_per_head(brief: str | None) -> int | None:
    m_ = re.search(r"(\d+(?:\.\d+)?)\s*k\s*(?:a|per)\s*head", brief or "", re.I)
    return int(float(m_.group(1)) * 1000) if m_ else None


def plan_and_quote(ctx: registry.ToolContext, on_step: Any) -> str:
    trip = _call(ctx, on_step, "get_trip", trip_id=ctx.trip_id).data
    dest, city = trip["destination"], trip["destination_city_code"]
    arrive_by = trip["must_arrive_by"][11:16] if trip.get("must_arrive_by") else None
    items: list[dict[str, Any]] = []
    picks: list[str] = []
    groups = sorted(trip["by_origin"].items(), key=lambda kv: -kv[1])

    for origin, n in groups:
        out = _call(ctx, on_step, "search_flights", trip_id=ctx.trip_id, origin=origin, destination=dest,
                    date=trip["start_date"], pax=n, arrive_by=arrive_by).data["options"]
        back = _call(ctx, on_step, "search_flights", trip_id=ctx.trip_id, origin=dest, destination=origin,
                     date=trip["end_date"], pax=n).data["options"]
        if not out:
            picks.append(f"{origin}: no flight lands by {arrive_by}. I need an earlier date or a later cutoff.")
        else:
            f = _pick_flight(out)
            items.append({"option_id": f["option_id"], "travellers": f"origin:{origin}"})
            hold = "can be held" if f["can_hold"] else "low-cost, ticketed once paid"
            picks.append(f"{origin} ({n}): out on {f['flight']} landing {f['arrives']}, "
                         f"{inr(f['per_pax_inr'] * 100)} a head ({hold}).")
        if back:
            f = _pick_flight([o for o in back if o["departs"] >= RETURN_AFTER] or back)
            items.append({"option_id": f["option_id"], "travellers": f"origin:{origin}"})
            picks[-1] = picks[-1].rstrip(".") + f"; back on {f['flight']} at {f['departs']}."
        for day in (trip["start_date"], trip["end_date"]):
            t = _call(ctx, on_step, "search_transfers", trip_id=ctx.trip_id, city_code=city, date=day, pax=n).data
            if t["options"]:
                items.append({"option_id": min(t["options"], key=lambda o: o["total_inr"])["option_id"],
                              "travellers": f"origin:{origin}"})

    infants = trip["pax_types"].get("infant", 0)
    rooms = math.ceil((trip["travellers"] - infants) / 2)
    hotels = _call(ctx, on_step, "search_hotels", trip_id=ctx.trip_id, city_code=city, check_in=trip["start_date"],
                   check_out=trip["end_date"], rooms=rooms).data["options"]
    if hotels:
        h = _pick_hotel(hotels, trip.get("brief"))
        items.append({"option_id": h["option_id"], "travellers": "all"})
        picks.append(_hotel_line(h, rooms, "Everyone"))
    else:
        used: set[str] = set()
        for origin, n in groups:  # no single hotel has the rooms: split the group by city of origin
            r = math.ceil(n / 2)
            opts = _call(ctx, on_step, "search_hotels", trip_id=ctx.trip_id, city_code=city,
                         check_in=trip["start_date"], check_out=trip["end_date"], rooms=r).data["options"]
            opts = [o for o in opts if o["hotel"] not in used]
            if not opts:
                picks.append(f"No hotel has {r} rooms left for the {origin} group.")
                continue
            h = _pick_hotel(opts, trip.get("brief"))
            used.add(h["hotel"])
            items.append({"option_id": h["option_id"], "travellers": f"origin:{origin}"})
            picks.append(_hotel_line(h, r, f"The {origin} group"))
    picks.append("Airport transfers both ways, one vehicle set per arriving flight.")

    q = _call(ctx, on_step, "build_quote", trip_id=ctx.trip_id, items=items).data
    payers = "; ".join(f"{b['payer']} {inr(b['inr'] * 100)}" for b in q["by_payer"][:4])
    more = len(q["by_payer"]) - 4
    head = (f"Quote ready: {inr(q['total_inr'] * 100)} for {trip['travellers']} travellers, "
            f"{inr(q['per_head_inr'] * 100)} a head.")
    budget = _budget_per_head(trip.get("brief"))
    if budget:
        gap = budget - q["per_head_inr"]
        head += (f" That's {inr(gap * 100)} a head under the {inr(budget * 100)} budget." if gap >= 0
                 else f" That's {inr(-gap * 100)} a head over the {inr(budget * 100)} budget.")
    lines = [head, "", *picks, "", f"Who pays: {payers}" + (f", and {more} more." if more > 0 else ".")]
    if q["warnings"]:
        lines += ["", "Watch out:", *[f"- {w}" for w in q["warnings"]]]
    lines += ["", "Say \"book it\" and I'll put this up for your approval. Nothing is booked until you approve."]
    return "\n".join(lines)


def _pick_hotel(options: list[dict[str, Any]], brief: str | None) -> dict[str, Any]:
    pool = [o for o in options if o["refundable"]] or options
    if re.search(r"\bhall\b", brief or "", re.I):  # the brief needs a venue: prefer hotels that have one
        pool = [o for o in pool if re.search(r"hall for|ballroom", o.get("notes") or "", re.I)] or pool
    return min(pool, key=lambda o: (-o["stars"], o["total_inr"]))


def _hotel_line(h: dict[str, Any], rooms: int, who: str) -> str:
    cancel = f", free cancellation until {h['cancel_by']}" if h["cancel_by"] else ", non-refundable"
    venue = f" {h['notes']}." if h.get("notes") else ""
    return f"{who}: {h['hotel']} ({h['stars']}-star, {h['area']}), {rooms} x {h['room']}{cancel}.{venue}"


def propose(ctx: registry.ToolContext, on_step: Any) -> str:
    q = (ctx.session.query(m.Quote).filter_by(trip_id=ctx.trip_id, status="draft")
         .order_by(m.Quote.created_at.desc()).first())
    if q is None:
        return "There's no draft quote yet. Ask me to plan the trip first."
    r = _call(ctx, on_step, "propose_booking", quote_id=q.id).data
    final = sum(1 for x in r["steps"] if x.endswith("(can't be undone)"))
    deadline = f" First deadline: {r['deadlines'][0]}." if r["deadlines"] else ""
    return (f"Booking proposed: {inr(r['total_charge_inr'] * 100)} in {len(r['steps'])} steps. Everything that can "
            f"be undone runs first; the {final} ticketing steps that can't be undone run last.{deadline} "
            "Review it in the change panel and approve when you're happy. Nothing is booked until then.")


def run(s: Session, trip_id: str, user_text: str, on_step: Any) -> str:
    ctx = registry.ToolContext(session=s, actor="copilot", trip_id=trip_id)
    try:
        if BOOK_WORDS.search(user_text):
            return propose(ctx, on_step)
        return plan_and_quote(ctx, on_step)
    except RuntimeError as e:
        return f"I hit a problem: {e}. Nothing was booked."
