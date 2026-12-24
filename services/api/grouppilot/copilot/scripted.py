"""Scripted copilot: the same tools in a fixed order, no model. Used when no API key is set, in tests, and as
the demo's safety net. It shows exactly the same steps on screen as the live copilot."""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from ..core import models as m
from ..core.money import inr
from ..tools import registry

BOOK_WORDS = re.compile(r"\b(book|propose|go ahead|confirm)\b", re.I)
MOVE_GROUP = re.compile(r"\bmove (?:the )?([a-z]+) (?:group|people|team|travellers|guests) (?:to|onto) (?:the )?"
                        r"(.+?)(?: flight| one)?[.!]?$", re.I)
DISRUPTED = re.compile(r"\b(cancell?ed|disrupt\w*|grounded|called off)\b", re.I)
FLIGHT_NO = re.compile(r"\b([A-Z0-9]{2}) ?(\d{3,4})\b")
MOVE_TRIP = re.compile(r"\b(?:push|postpone|reschedul\w*|shift|move)\b[^.?!]*\b(?:offsite|trip|dates?|week|event)\b"
                       r"|\bplans? (?:have |has )?changed\b", re.I)
PICK_OPTION = re.compile(r"\b(?:go with|pick|choose|take)\s+(?:option\s*)?(\d)\b|\boption\s*(\d)\b", re.I)
CANCEL_TRIP = re.compile(r"\bcancel(?:s|led|ling)?\b[^.?!]*\b(?:offsite|trip|event|wedding|everything|whole)\b"
                         r"|\b(?:offsite|trip|event|wedding) (?:is|has been|got) (?:off|cancell?ed|called off)\b", re.I)
DROP_OUT = re.compile(r"\b(?:dropp?(?:ed|ing)? out|drop out|not coming|can'?t (?:come|join|make it|travel)"
                      r"|won'?t (?:come|join|make it|be (?:coming|joining))|pulled out|remove|take off)\b", re.I)
NEW_NAME = re.compile(r"\b(?:should (?:be|say)|is (?:actually|really)|says|to|spelt|spelled)\s+"
                      r"((?:[A-Z]\.|[A-Z][\w'-]+)(?:\s+(?:[A-Z]\.|[A-Z][\w'-]+))+)")
JOIN = re.compile(r"\b(?:joining|joins?|joined|coming along|to the (?:trip|group|offsite|list))\b", re.I)
CITIES = {"mumbai": "BOM", "delhi": "DEL", "bengaluru": "BLR", "bangalore": "BLR", "chennai": "MAA",
          "hyderabad": "HYD", "kolkata": "CCU", "pune": "PNQ", "ahmedabad": "AMD", "jaipur": "JAI"}
NOT_NAMES = re.compile(r"\b(?:Add|Please|Can|Could|Also|And|We|One|Two|Three|More|People|From|What|Zenith|New|"
                       + "|".join(c.title() for c in CITIES) + r")\b")
TODO_WORDS = {"cruise": "cruise", "boat": "boat", "dinner": "dinner", "shack": "dinner", "spice": "spice",
              "farm": "spice", "folk": "folk", "dance": "folk"}
TODO_ASK = re.compile(r"\b(?:things to do|experiences?|activit(?:y|ies)|sightseeing|cruise|boat|dinner|spice farm|"
                      r"folk dance)\b", re.I)
NAME_WORDS = re.compile(r"\b(?:name|spelt|spelled|spelling|typo|passport|aadhaar|ID)\b", re.I)
SINGLE_ROOM = re.compile(r"\bsingle[- ]room\b.*?\bfor ([a-z]+)", re.I)
CITIES = {"delhi": "DEL", "new delhi": "DEL", "mumbai": "BOM", "bombay": "BOM", "bengaluru": "BLR",
          "bangalore": "BLR", "goa": "GOI", "udaipur": "UDR", "jaipur": "JAI"}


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


def _draft(ctx: registry.ToolContext) -> dict[str, Any] | None:
    q = (ctx.session.query(m.Quote).filter_by(trip_id=ctx.trip_id, status="draft")
         .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())
    return q.data if q else None


def _option(ctx: registry.ToolContext, option_id: str) -> dict[str, Any]:
    row = ctx.session.query(m.SearchOption).filter_by(trip_id=ctx.trip_id, option_id=option_id).one()
    return row.data


def _revised(r: dict[str, Any], lead: str) -> str:
    sign = lambda x: ("+" if x >= 0 else "-") + inr(abs(x) * 100)  # noqa: E731
    lines = [lead, "", f"New total {inr(r['total_inr'] * 100)} ({sign(r['total_change_inr'])}), "
                       f"{inr(r['per_head_inr'] * 100)} a head ({sign(r['per_head_change_inr'])})."]
    if r["payer_changes"]:
        lines.append("Who pays more or less: " + "; ".join(f"{p['payer']} {sign(p['change_inr'])}"
                                                           for p in r["payer_changes"][:4]) + ".")
    fresh = [w for w in r["warnings"] if not w.startswith(("Low-cost", "TBO books"))]
    if fresh:
        lines += ["", "Watch out:", *[f"- {w}" for w in fresh]]
    lines += ["", "Say \"book it\" when you're happy. Nothing is booked until you approve."]
    return "\n".join(lines)


def move_group(ctx: registry.ToolContext, on_step: Any, city: str, target: str) -> str:
    draft = _draft(ctx)
    if draft is None:
        return "There's no quote to change yet. Ask me to plan the trip first."
    trip = _call(ctx, on_step, "get_trip", trip_id=ctx.trip_id).data
    code = CITIES.get(city.lower(), city.upper())
    if code not in trip["by_origin"]:
        return f"No one on this trip flies from {city}. Groups: {', '.join(trip['by_origin'])}."
    home = re.search(r"\b(back|return|home)\b", target, re.I) is not None
    target = re.sub(r"\b(back|return|home|flight)\b", "", target, flags=re.I).strip()
    dest = trip["destination"]
    orig, to, day = (dest, code, trip["end_date"]) if home else (code, dest, trip["start_date"])
    current = next((ln["option_id"] for ln in draft["lines"] if ln["product"] == "air"
                    and _option(ctx, ln["option_id"])["origin"] == orig
                    and _option(ctx, ln["option_id"])["destination"] == to), None)
    if current is None:
        return f"The quote has no {orig} to {to} flight to swap."
    arrive_by = trip["must_arrive_by"][11:16] if trip.get("must_arrive_by") and not home else None
    opts = _call(ctx, on_step, "search_flights", trip_id=ctx.trip_id, origin=orig, destination=to, date=day,
                 pax=trip["by_origin"][code], arrive_by=arrive_by).data["options"]
    want = target.lower()
    pick = (next((o for o in opts if o["airline"].lower() == want), None)
            or next((o for o in opts if o["flight"].lower().replace(" ", "") == want.replace(" ", "")), None)
            or next((o for o in opts if want and want in o["airline"].lower()), None))
    if pick is None:
        shown = ", ".join(f"{o['flight']} ({o['airline']}, {o['departs']})" for o in opts)
        return f"I couldn't find a {target} flight from {orig} to {to} on that day. Options: {shown}."
    r = _call(ctx, on_step, "revise_quote", trip_id=ctx.trip_id,
              move=[{"from_option_id": current, "to_option_id": pick["option_id"], "travellers": f"origin:{code}"}]
              ).data
    hold = "It's a full-service fare, so it can be held until ticketing." if pick["can_hold"] else \
        "It's a low-cost fare, so it can't be held."
    lead = (f"Moved the {code} group ({trip['by_origin'][code]}) to {pick['flight']}, {pick['airline']}, "
            f"leaving {pick['departs']} and landing {pick['arrives']}, at {inr(pick['per_pax_inr'] * 100)} a head. "
            + hold)
    return _revised(r, lead)


def single_room(ctx: registry.ToolContext, on_step: Any, name: str) -> str:
    draft = _draft(ctx)
    if draft is None:
        return "There's no quote to change yet. Ask me to plan the trip first."
    found = _call(ctx, on_step, "find_travellers", trip_id=ctx.trip_id, query=name).data["travellers"]
    if len(found) != 1:
        names = ", ".join(t["name"] for t in found[:6])
        return (f"I found {len(found)} travellers matching {name}" + (f": {names}" if names else "")
                + ". Which one?")
    t = found[0]
    line = next((ln for ln in draft["lines"] if ln["product"] == "hotel" and t["id"] in ln["travellers"]), None)
    if line is None:
        return f"{t['name']} has no hotel room in the quote yet."
    twin = _option(ctx, line["option_id"])
    trip = _call(ctx, on_step, "get_trip", trip_id=ctx.trip_id).data
    opts = _call(ctx, on_step, "search_hotels", trip_id=ctx.trip_id, city_code=trip["destination_city_code"],
                 check_in=trip["start_date"], check_out=trip["end_date"], rooms=1, adults_per_room=1).data["options"]
    same = [o for o in opts if o["hotel"] == twin["hotel_name"]] or opts
    same = [o for o in same if o["refundable"]] or same
    pick = (next((o for o in same if o["room"] == twin["room_name"]), None)
            or min(same, key=lambda o: o["total_inr"]))
    r = _call(ctx, on_step, "revise_quote", trip_id=ctx.trip_id,
              move=[{"from_option_id": line["option_id"], "to_option_id": pick["option_id"], "travellers": t["id"],
                     "is_topup": True}]).data
    paid = next((p["change_inr"] for p in r["payer_changes"] if p["payer"] == t["household_payer"]), None)
    lead = (f"{t['name']} now has a single {pick['room']} at {pick['hotel']}, as a top-up "
            + (f"{t['household_payer']} pays ({inr(paid * 100)} with markup). " if paid else "they pay. ")
            + "Their roommate keeps a twin room to themselves.")
    return _revised(r, lead)


def _open_rebooking(ctx: registry.ToolContext) -> m.Change | None:
    return (ctx.session.query(m.Change).filter_by(trip_id=ctx.trip_id, kind="disruption_rebook", status="proposed")
            .order_by(m.Change.created_at.desc()).first())


def disruption(ctx: registry.ToolContext, on_step: Any, user_text: str) -> str:
    """An airline cancelled a flight: find it, propose the rebooking, and explain it. If the agent names one of
    the listed flights, propose that one instead."""
    found = _call(ctx, on_step, "find_disruptions", trip_id=ctx.trip_id).data
    if not found["count"]:
        return ("TBO shows no cancelled flights on this trip's bookings. If the airline told you first, it can "
                "take a few minutes to show at TBO. Ask me again shortly.")
    r = _call(ctx, on_step, "propose_rebooking", trip_id=ctx.trip_id).data
    wanted = {f"{a}{n}" for a, n in FLIGHT_NO.findall(user_text.upper())}
    cancelled = {a["flight"].replace(" ", "") for a in found["affected"]}
    choose = {}
    for f in r["flights"]:
        pick = next((o for o in f["options"] if o["flight"].replace(" ", "") in wanted - cancelled), None)
        if pick and pick["option_id"] != f["picked"]:
            choose[f["cancelled_option_id"]] = pick["option_id"]
    if choose:
        r = _call(ctx, on_step, "propose_rebooking", trip_id=ctx.trip_id, choose=choose).data
    return _rebooking_reply(ctx, found, r)


def _day(iso: str) -> str:
    return f"{date.fromisoformat(iso[:10]):%d %b}"


def _rebooking_reply(ctx: registry.ToolContext, found: dict[str, Any], r: dict[str, Any]) -> str:
    names = {p.id: p.data["name"] for p in ctx.session.query(m.Payer).filter_by(trip_id=ctx.trip_id)}
    lines = []
    for a in found["affected"]:
        lines.append(f"{a['flight']} {a['route']} on {_day(a['date'])} is cancelled by the airline: "
                     f"{len(a['travellers'])} travellers on PNR {a['pnr']} ({a['status']}).")
    lines.append("")
    for f in r["flights"]:
        pick = next(o for o in f["options"] if o["option_id"] == f["picked"])
        kind = "low-cost, ticketed once paid" if pick["low_cost"] else "full-service, held first"
        lines.append(f"I'd move the {f['travellers']} on {f['cancelled']} to {pick['flight']}, leaving "
                     f"{pick['departs']} and landing {pick['arrives']} on {_day(pick['date'])}, at "
                     f"{inr(pick['per_pax_inr'] * 100)} a head ({kind}).")
        others = [o for o in f["options"] if o["option_id"] != f["picked"]]
        if others:
            lines.append("Other options: " + "; ".join(
                f"{o['flight']} at {o['departs']}, lands {o['arrives']}, {inr(o['per_pax_inr'] * 100)} a head"
                for o in others) + ". Name one and I'll switch.")
    lines += ["", f"Refunds: {inr(r['total_refund_inr'] * 100)}, through a change request with the airline at no "
                  f"charge. New fares: {inr(r['total_charge_inr'] * 100)}."]
    if r.get("net_by_payer"):
        def net(v: str) -> str:
            return f"gets {v.lstrip('-')} back" if v.startswith("-") else f"pays {v} more"

        lines.append("Net for each payer: " + "; ".join(f"{names.get(p, p)} {net(v)}" for p, v in
                                                       list(r["net_by_payer"].items())[:4]) + ".")
    lines += [f"- {a}" for a in r["after"]]
    final = sum(1 for x in r["steps"] if x.endswith("(can't be undone)"))
    lines += ["", f"The change has {len(r['steps'])} steps; {final} can't be undone and run last. Review it in the "
                  "change panel and approve when you're happy. Nothing changes until you approve."]
    return "\n".join(lines)


def _booked(ctx: registry.ToolContext) -> bool:
    return ctx.session.query(m.Booking).filter(m.Booking.trip_id == ctx.trip_id,
                                               m.Booking.status.in_(("ticketed", "confirmed"))).count() > 0


def _move_options(ctx: registry.ToolContext) -> dict[int, m.Quote]:
    rows = (ctx.session.query(m.Quote).filter_by(trip_id=ctx.trip_id, status="option")
            .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).all())
    out: dict[int, m.Quote] = {}
    for q in rows:
        n = (q.data.get("plan_change") or {}).get("n")
        if n and n not in out:
            out[n] = q
    return out


def _dates(a: str, b: str) -> str:
    x, y = date.fromisoformat(a), date.fromisoformat(b)
    return f"{x.day} to {y.day} {y:%b}" if x.month == y.month else f"{x.day} {x:%b} to {y.day} {y:%b}"


def _signed(inr_value: int) -> str:
    return f"{inr(inr_value * 100)} more" if inr_value >= 0 else f"{inr(-inr_value * 100)} less"


def move_trip(ctx: registry.ToolContext, on_step: Any) -> str:
    r = _call(ctx, on_step, "compare_trip_moves", trip_id=ctx.trip_id).data
    cur = r["current"]
    air = sum(x["charge_inr"] for x in r["cancellation_lines"] if "PNR" in x["what"])
    rest = r["cancellation_inr"] - air
    lines = [f"Here are {len(r['options'])} ways to move the trip. Letting go of today's bookings costs "
             f"{inr(r['cancellation_inr'] * 100)} in cancellation charges.", "",
             f"Today: {_dates(cur['start'], cur['end'])} at {cur['hotel']}, {inr(cur['paid_inr'] * 100)} paid. "
             f"Cancelling the flights costs {inr(air * 100)} under TBO's fare rules; the hotel and transfers "
             + ("are still free to cancel." if rest == 0 else f"cost {inr(rest * 100)}."), ""]
    budget = _budget_per_head(_trip_brief(ctx))
    for o in r["options"]:
        where = f"{o['hotel']} (same hotel)" if o["same_hotel"] else o["hotel"]
        head = f"{inr(o['per_head_inr'] * 100)} a head"
        if budget:
            gap = budget - o["per_head_inr"]
            head += " (under budget)" if gap >= 0 else f" ({inr(-gap * 100)} over budget)"
        land = ("Everyone lands in time." if not o["late_groups"]
                else f"{', '.join(o['late_groups'])} lands after the cutoff.")
        lines.append(f"Option {o['n']}: {_dates(*o['dates'].split(' to '))} at {where}. New total "
                     f"{inr(o['new_total_inr'] * 100)}, {_signed(o['price_diff_inr'])} than today. Extra to pay "
                     f"{inr(o['extra_inr'] * 100)} with the charges. {head}. {land}")
        if o["experiences_lost"]:
            lines[-1] += f" No room that day for: {', '.join(o['experiences_lost'])}, so it isn't in this price."
    extras: dict[str, dict[str, Any]] = {}
    for o in r["options"]:
        for e in o["things_to_do"]:
            if not e["included"]:
                extras.setdefault(e["name"], {**e, "on": []})["on"].append(str(o["n"]))
    if extras:
        lines += ["", "To add on day one: " + "; ".join(
            f"{e['name']}, {inr(e['per_head_inr'] * 100)} a head "
            + ("(any option)" if len(e["on"]) == len(r["options"]) else f"(option {' or '.join(e['on'])})")
            for e in extras.values()) + "."]
    lines += ["", "Say \"go with option 2\" (or any number, and anything to add) and I'll put it up for your approval. "
                  "Nothing is cancelled or booked until you approve."]
    return "\n".join(lines)


def _trip_brief(ctx: registry.ToolContext) -> str | None:
    trip = ctx.session.get(m.Trip, ctx.trip_id)
    return str(trip.data.get("brief") or "") if trip else None


def pick_move(ctx: registry.ToolContext, on_step: Any, n: int, text: str = "") -> str:
    q = _move_options(ctx).get(n)
    if q is None:
        return f"I don't have an option {n}. Ask me to compare the options again."
    found = q.data["plan_change"].get("things_to_do") or []
    wanted = _wanted(text, found)
    add = [e for e in wanted if not e["included"]]
    asked = {TODO_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in TODO_WORDS}
    full = sorted(k for k in asked if not any(k in e["name"].lower() for e in wanted))
    r = _call(ctx, on_step, "propose_trip_move", trip_id=ctx.trip_id, quote_id=q.id,
              add_experiences=[e["option_id"] for e in add]).data
    pc = q.data["plan_change"]
    net = r["net_inr"]
    trip = ctx.session.get(m.Trip, ctx.trip_id)
    payer = ctx.session.get(m.Payer, trip.data.get("sponsor_payer_id") or "") if trip else None
    sponsor = (payer.data.get("name") if payer else None) or "the sponsor"
    return "\n".join([
        f"Option {n} is ready for your approval: {_dates(pc['start'], pc['end'])} at {pc['hotel']}"
        + (f", with the {' and the '.join(e['name'][0].lower() + e['name'][1:] for e in add)} added." if add else ".")
        + (f" There's no room for the {' or the '.join(full)} that day, so I left it out." if full else ""), "",
        f"Net to pay: {inr(net * 100) if net >= 0 else '-' + inr(-net * 100)}, including "
        f"{inr(r['cancellation_inr'] * 100)} in cancellation charges"
        + (f" and {inr(sum(e['total_paise'] for e in add))} for {'the extra' if len(add) == 1 else 'the extras'}. {sponsor} "
           "carries the charges as the payer who " if add else f", which {sponsor} carries as the payer who ") +
        "asked for the change. Everyone else is refunded what they paid and charged their share of the new trip.", "",
        "Order: the new flights, hotel and transfers are booked first. The old bookings are cancelled only after that, "
        "so if the new trip can't be booked, the original stays in place. TBO can't amend a booking, so this is "
        "cancel and rebook.",
        "", "Open the change panel and approve when you're happy. Nothing changes until you approve."])


def _named(ctx: registry.ToolContext, text: str) -> list[m.Traveller]:
    """Travellers whose full name is in the message, in the order they were mentioned."""
    low = text.lower()
    hits = [(low.find(t.data["full_name"].lower()), t) for t in ctx.session.query(m.Traveller).filter_by(
        trip_id=ctx.trip_id, status="active") if t.data["full_name"].lower() in low]
    return [t for _, t in sorted(hits, key=lambda x: x[0])]


def cancel_trip(ctx: registry.ToolContext, on_step: Any) -> str:
    r = _call(ctx, on_step, "propose_calling_off_trip", trip_id=ctx.trip_id).data
    by = r["charges_by_product_inr"]
    word = {"air": "flights", "hotel": "hotel", "transfer": "transfers", "experience": "things to do"}
    costs = [f"{word[k]} {inr(v * 100)}" for k, v in by.items() if v]
    free = [word[k] for k, v in by.items() if not v]
    line = f"Cancelling today costs {inr(r['cancellation_inr'] * 100)}"
    line += f" ({', '.join(costs)})" if costs else ""
    listed = " and ".join(filter(None, [", ".join(free[:-1]), *free[-1:]]))
    line += f". The {listed} can still be cancelled free." if free else "."
    return "\n".join([
        f"If the trip is cancelled today, {inr(-r['net_inr'] * 100)} comes back out of {inr(r['paid_inr'] * 100)} paid.",
        "", line, "",
        "Each payer gets back what they paid, and the cancellation charges go to the sponsor. Airline refunds arrive "
        "once the airline works each request, so those tickets show as pending until then.", "",
        "It's ready for your approval. Nothing is cancelled until you approve."])


def drop_out(ctx: registry.ToolContext, on_step: Any, people: list[m.Traveller]) -> str:
    r = _call(ctx, on_step, "propose_drop_travellers", trip_id=ctx.trip_id, traveller_ids=[t.id for t in people]).data
    net = r["net_inr"]
    lines = [f"I've lined up taking {r['leaving']} off the trip. {r['travellers_after']} people still travel, and "
             "nobody else's flights change.", "",
             f"Flights: {r['tickets_cancelled']} tickets cancelled for {inr(r['cancellation_inr'] * 100)} under the "
             "airline's fare rules. Seats already ticketed for everyone else stay as they are."]
    if r.get("rooms"):
        lines.append(f"Hotel: {r['rooms']['before']} becomes {r['rooms']['after']}. The new booking is made before "
                     "the old one is cancelled." if "kept" not in r["rooms"]["after"] else f"Hotel: {r['rooms']['after']}. I won't give up rooms before the smaller booking is safe.")
    lines += ["Transfers: same vehicles, so no change.", "",
              f"{inr(-net * 100)} comes back overall, after the charges." if net < 0
              else f"Net to pay: {inr(net * 100)}, because the charges are more than the refunds.", "",
              "It's ready for your approval. Nothing changes until you approve."]
    return "\n".join(lines)


def fix_name(ctx: registry.ToolContext, on_step: Any, who: m.Traveller, new_name: str) -> str:
    r = _call(ctx, on_step, "propose_name_correction", trip_id=ctx.trip_id, traveller_id=who.id, new_name=new_name).data
    return "\n".join([
        f"I've lined up correcting {r['old_name']} to {r['new_name']} on {r['tickets']} tickets.", "",
        "A ticketed name can't be edited through TBO, so each ticket goes to the airline as a reissue request. The "
        "airline decides it and sets any fee, and the request shows as open until it answers.", "",
        "The ticket stays valid in the old name until then. It's ready for your approval."])


def _wanted(text: str, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The experiences a message names, by a word like cruise or dinner."""
    keys = {TODO_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in TODO_WORDS}
    return [e for e in found if any(k in e["name"].lower() for k in keys)]


def experiences(ctx: registry.ToolContext, on_step: Any, text: str) -> str:
    from ..safewrite.replan import with_markup

    trip = _call(ctx, on_step, "get_trip", trip_id=ctx.trip_id).data
    day = date.fromisoformat(trip["start_date"])
    found = _call(ctx, on_step, "search_experiences", trip_id=ctx.trip_id, city_code=trip["destination_city_code"],
                  date=trip["start_date"], pax=trip["travellers"]).data["options"]
    lines = [f"- {e['name']}, {e['starts']}: {inr(with_markup(e['per_person_inr'] * 100))} a head" for e in found]
    picks = _wanted(text, found)
    if not picks:
        asked = any(w in TODO_WORDS for w in re.findall(r"[a-z]+", text.lower()))
        head = (f"That one has no room for {trip['travellers']} on {day:%d %b}. These do:" if asked and found
                else f"On {day:%d %b}, these have room for all {trip['travellers']}:")
        return "\n".join([head, "", *lines, "", 'Say "add the" and its name, and I\'ll put it up for your approval.']
                         if found else [f"Nothing has room for {trip['travellers']} on {day:%d %b}."])
    r = _call(ctx, on_step, "propose_experience", trip_id=ctx.trip_id, option_ids=[e["option_id"] for e in picks]).data
    budget = _budget_per_head(trip.get("brief"))
    over = f", against the {inr(budget * 100)} budget" if budget else ""
    return "\n".join([
        f"I've lined up {r['adding']} for all {trip['travellers']}: {inr(r['total_charge_inr'] * 100)}, "
        f"{inr(r['per_head_inr'] * 100)} a head.", "",
        f"That takes the trip to {inr(r['new_per_head_inr'] * 100)} a head{over}. The same people pay as for the rest "
        "of the trip.", "", "It's ready for your approval. Nothing is booked until you approve."])


def join_late(ctx: registry.ToolContext, on_step: Any, text: str) -> str:
    names = re.findall(r"\b[A-Z][\w'-]+(?: [A-Z][\w'-]+)+", NOT_NAMES.sub(",", text))
    origin = next((code for c, code in CITIES.items() if re.search(rf"\b{c}\b", text, re.I)), None)
    if not names or origin is None:
        return ("Who's joining, and from which city? Give me full names as on their ID, for example \"Isha Kapoor and "
                "Dev Malhotra are joining from Mumbai\".")
    r = _call(ctx, on_step, "propose_join_travellers", trip_id=ctx.trip_id, names=names, origin=origin).data
    out, back = r["flights"]
    budget = _budget_per_head(_trip_brief(ctx))
    return "\n".join([
        f"I've lined up {r['joining']}. That makes {r['travellers_after']} travellers, and nobody else's bookings or "
        "bill change.", "",
        f"Flights: {'the same flights as the group from their city' if r['same_flights'] else 'the group flights are full, so the best others are'}, "
        f"{out} and {back}, at today's fare.",
        f"Hotel: {r['room']}.",
        "Transfers: " + (f"{r['own_transfers']} of their own, because the group's vehicles are full."
                         if r["own_transfers"] else "seats in the group's vehicles."), "",
        f"{inr(r['net_inr'] * 100)} in all, {inr(r['per_head_inr'] * 100)} a head"
        + (f" against the {inr(budget * 100)} budget" if budget else "") + f", paid by {' and '.join(r['payers'])}.", "",
        "It's ready for your approval. Nothing is booked until you approve."])


def after_booking(ctx: registry.ToolContext, on_step: Any, text: str) -> str | None:
    """Everyday changes to a booked trip: a wrong name, people dropping out or joining, the whole trip off."""
    if not _booked(ctx):
        return None
    people = _named(ctx, text)
    if people and NAME_WORDS.search(text) and (nn := NEW_NAME.search(text[text.lower().find(
            people[0].data["full_name"].lower()) + len(people[0].data["full_name"]):])):
        return fix_name(ctx, on_step, people[0], nn.group(1))
    if people and DROP_OUT.search(text):
        return drop_out(ctx, on_step, people)
    if JOIN.search(text) and not DROP_OUT.search(text) and not TODO_ASK.search(text) and not MOVE_TRIP.search(text):
        return join_late(ctx, on_step, text)
    if CANCEL_TRIP.search(text) and not FLIGHT_NO.search(text.upper()):
        return cancel_trip(ctx, on_step)
    if TODO_ASK.search(text) and not PICK_OPTION.search(text) and not MOVE_TRIP.search(text):
        return experiences(ctx, on_step, text)
    if DROP_OUT.search(text) and not MOVE_TRIP.search(text):
        return "Who's dropping out? Tell me their full names, as on the traveller list."
    return None


def run(s: Session, trip_id: str, user_text: str, on_step: Any) -> str:
    ctx = registry.ToolContext(session=s, actor="copilot", trip_id=trip_id)
    try:
        if reply := after_booking(ctx, on_step, user_text):
            return reply
        if DISRUPTED.search(user_text) or (FLIGHT_NO.search(user_text.upper()) and _open_rebooking(ctx)):
            return disruption(ctx, on_step, user_text)
        if (pk := PICK_OPTION.search(user_text)) and _move_options(ctx):
            return pick_move(ctx, on_step, int(pk.group(1) or pk.group(2)), user_text)
        if MOVE_TRIP.search(user_text) and not MOVE_GROUP.search(user_text.strip()) and _booked(ctx):
            return move_trip(ctx, on_step)
        if BOOK_WORDS.search(user_text):
            return propose(ctx, on_step)
        if mv := MOVE_GROUP.search(user_text.strip()):
            return move_group(ctx, on_step, mv.group(1), mv.group(2))
        if sr := SINGLE_ROOM.search(user_text):
            return single_room(ctx, on_step, sr.group(1))
        return plan_and_quote(ctx, on_step)
    except RuntimeError as e:
        return f"I hit a problem: {e}. Nothing was booked."
