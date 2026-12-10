"""Quality checks for a planned trip: is the copilot's plan as good as the scripted plan?

Used by the recorded-conversation tests and by `python -m grouppilot.copilot.recorder` to grade a live run while
tuning the prompt. Each check returns a plain sentence when it fails, so a failing run reads like a review.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.orm import Session

from ..core import models as m
from . import scripted

BOOK = scripted.BOOK_WORDS
RUPEES = re.compile(r"₹\s?([\d,]+)")


def _opts(s: Session, trip_id: str) -> dict[str, dict[str, Any]]:
    return {r.option_id: r.data for r in s.query(m.SearchOption).filter_by(trip_id=trip_id)}


def _compact(o: dict[str, Any]) -> dict[str, Any]:
    return {"flight": o["flight_number"], "per_pax_inr": o["per_pax_paise"] // 100, "can_hold": o["can_hold"],
            "arrives": o["arrives_at"][11:16], "departs": o["departs_at"][11:16]}


def plan_failures(s: Session, trip_id: str, refine: bool = False) -> list[str]:
    """Check the trip's latest draft quote against the planning rules in prompt.py and scripted.py. After a
    refine turn the agent has overridden the rules on purpose, so only coverage and timing are checked."""
    trip = s.get(m.Trip, trip_id).data
    q = (s.query(m.Quote).filter_by(trip_id=trip_id, status="draft")
         .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())
    if q is None:
        return ["No draft quote was built."]
    quote, opts, out = q.data, _opts(s, trip_id), []
    travellers = {t.id: t for t in s.query(m.Traveller).filter_by(trip_id=trip_id, status="active")}
    origins = sorted({t.origin for t in travellers.values()})
    dest, start, end = trip["destination"], trip["start_date"], trip["end_date"]
    cutoff = trip.get("must_arrive_by")

    for w in quote["warnings"]:
        if "don't have" in w or "no payer" in w or "already have" in w or "live elsewhere" in w:
            out.append(f"Quote warning: {w}")

    used = {ln["option_id"] for ln in quote["lines"]}
    flights = [opts[o] | {"option_id": o} for o in used if o.startswith("F")]
    for origin in origins:
        for leg, frm, to, day in (("out", origin, dest, start), ("home", dest, origin, end)):
            picked = [f for f in flights if f["origin"] == frm and f["destination"] == to]
            if len(picked) != 1:
                out.append(f"{origin} group: expected one {leg} flight, found {len(picked)}.")
                continue
            f = picked[0]
            same_day = [o for o in opts.values() if "flight_number" in o and o["origin"] == frm
                        and o["destination"] == to and o["departs_at"][:10] == day]
            pool = {o["flight_number"]: _compact(o) for o in same_day}.values()
            if leg == "out" and cutoff:
                if f["arrives_at"] > cutoff:
                    out.append(f"{origin} group lands {f['arrives_at'][11:16]}, after {cutoff[11:16]}.")
                pool = [o for o in pool if o["arrives"] <= cutoff[11:16]]
            else:
                pool = [o for o in pool if o["departs"] >= scripted.RETURN_AFTER] or list(pool)
                if f["departs_at"][11:16] < scripted.RETURN_AFTER and len(pool) and \
                        pool[0]["departs"] >= scripted.RETURN_AFTER:
                    out.append(f"{origin} group flies home at {f['departs_at'][11:16]}, before "
                               f"{scripted.RETURN_AFTER}, though a later flight exists.")
            if pool and not refine:
                best = scripted._pick_flight(list(pool))
                if best["flight"] != f["flight_number"]:
                    out.append(f"{origin} {leg}: picked {f['flight_number']} where the rule picks {best['flight']}.")

    hotels = [opts[o] for o in used if o.startswith("H")]
    if not hotels:
        out.append("No hotel in the quote.")
    if re.search(r"\bhall\b", trip.get("brief") or "", re.I):
        if not any(re.search(r"hall for|ballroom", h.get("notes") or "", re.I) for h in hotels):
            out.append("The brief asks for a hall, but no hotel in the quote has one.")
    if any(not h["refundable"] for h in hotels):
        out.append("A hotel rate in the quote is non-refundable.")

    days = {}
    for ln in quote["lines"]:
        if ln["product"] == "transfer":
            day = (opts[ln["option_id"]].get("service_date") or "")[:10]
            for tid in ln["travellers"]:
                days.setdefault(travellers[tid].origin if tid in travellers else "?", set()).add(day)
    for origin in origins:
        missing = {start, end} - days.get(origin, set())
        if missing:
            out.append(f"{origin} group has no transfer on {', '.join(sorted(missing))}.")
    return out


def reply_failures(s: Session, trip_id: str, reply: str, tool_results: list[Any],
                   refine: bool = False) -> list[str]:
    """Check what the copilot told the agent: total, per head, budget, warnings, and no invented prices."""
    trip = s.get(m.Trip, trip_id).data
    q = (s.query(m.Quote).filter_by(trip_id=trip_id, status="draft")
         .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())
    out: list[str] = []
    said = {int(x.replace(",", "")) for x in RUPEES.findall(reply)}
    if q is not None:
        total, head = round(q.total_paise / 100), round(q.data["per_head_paise"] / 100)
        if total not in said:
            out.append(f"The reply doesn't give the total, ₹{total:,}.")
        if head not in said:
            out.append(f"The reply doesn't give the per-head price, ₹{head:,}.")
        budget = scripted._budget_per_head(trip.get("brief"))
        if budget and not refine and not re.search(r"budget", reply, re.I):
            out.append("The brief has a budget, but the reply doesn't compare the plan with it.")
        if not refine and any(w.startswith("Low-cost") for w in q.data["warnings"]) and not re.search(
                r"can'?t be held|cannot be held|low-cost|ticketed (once|when) paid", reply, re.I):
            out.append("The quote warns that low-cost fares can't be held, but the reply doesn't say so.")
    if not re.search(r"approv", reply, re.I):
        out.append("The reply doesn't say that booking waits for the agent's approval.")

    return out + untraced_rupees(reply, tool_results, trip.get("brief"))


def untraced_rupees(reply: str, tool_results: list[Any], brief: str | None) -> list[str]:
    """Every rupee amount must come from a tool result, the brief, or a difference of two of them."""
    known: set[int] = set()
    for r in tool_results:
        text = json.dumps(r, ensure_ascii=False)
        known |= {int(n) for n in re.findall(r"\d+", text)}
        known |= {int(n.replace(",", "")) for n in re.findall(r"\d{1,3}(?:,\d{2,3})+", text)}  # "₹1,344" strings
    known |= {int(x.replace(",", "")) * (1000 if k else 1)
              for x, k in re.findall(r"(\d[\d,]*)\s*(k)?\b", brief or "", re.I)}
    out = []
    for amt in sorted({int(x.replace(",", "")) for x in RUPEES.findall(reply)}):
        if amt in known or any((a - amt) in known for a in known if a > amt):
            continue
        out.append(f"₹{amt:,} in the reply doesn't come from any tool result.")
    return out


def disruption_failures(s: Session, trip_id: str, reply: str, tool_results: list[Any]) -> list[str]:
    """After the agent reports a cancelled flight: did the copilot check TBO, propose one rebooking, and explain
    it without inventing prices? If TBO shows nothing cancelled, it must say so and propose nothing."""
    found = [r for r in tool_results if isinstance(r, dict) and "affected" in r and "count" in r]
    if not found:
        return ["The copilot didn't check TBO for cancelled flights (find_disruptions)."]
    latest, out = found[-1], []
    rebooking = (s.query(m.Change).filter_by(trip_id=trip_id, kind="disruption_rebook", status="proposed")
                 .order_by(m.Change.created_at.desc()).first())
    if not latest["count"]:
        if rebooking is not None:
            out.append("TBO shows nothing cancelled, but a rebooking was proposed.")
        if not re.search(r"\b(no|none|nothing|not)\b[^.]*cancel", reply, re.I):
            out.append("The reply doesn't say that no flight is cancelled.")
        return out
    if rebooking is None:
        out.append("A flight is cancelled, but no rebooking was proposed.")
    for a in latest["affected"]:
        if a["flight"] not in reply and a["flight"].replace(" ", "") not in reply:
            out.append(f"The reply doesn't name the cancelled flight, {a['flight']}.")
    if not re.search(r"refund", reply, re.I):
        out.append("The reply doesn't explain the refund.")
    if not re.search(r"approv", reply, re.I):
        out.append("The reply doesn't say that the rebooking waits for the agent's approval.")
    trip = s.get(m.Trip, trip_id).data
    return out + untraced_rupees(reply, tool_results, trip.get("brief"))


def booking_failures(out: dict[str, Any]) -> list[str]:
    fails = []
    if not any(st["tool"] == "propose_booking" and st["ok"] for st in out["steps"]):
        fails.append("The agent asked to book, but no booking was proposed.")
    if not re.search(r"approv", out["reply"], re.I):
        fails.append("The reply doesn't say that booking waits for the agent's approval.")
    return fails


def grade(s: Session, trip_id: str, user: str, out: dict[str, Any], tool_results: list[Any],
          refine: bool = False) -> list[str]:
    """Grade one turn by what it did: a disruption check, a booking proposal, or a plan or refine."""
    tools = {st["tool"] for st in out["steps"]}
    if "find_disruptions" in tools or scripted.DISRUPTED.search(user):
        return disruption_failures(s, trip_id, out["reply"], tool_results)
    if "propose_booking" in tools or BOOK.search(user):
        return booking_failures(out)
    return check_turn(s, trip_id, out["reply"], tool_results, refine)


def check_turn(s: Session, trip_id: str, reply: str, tool_results: list[Any], refine: bool = False) -> list[str]:
    return plan_failures(s, trip_id, refine) + reply_failures(s, trip_id, reply, tool_results, refine)
