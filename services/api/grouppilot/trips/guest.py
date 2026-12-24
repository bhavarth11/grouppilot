"""Guest links and who pays.

Every household gets a link, and so does every sponsor (the company, or a host covering other households). A link
shows the travellers, the quote lines charged to that wallet and what is still owed, and takes a mock payment. The
token is an HMAC of the id, so it needs no table and can't be guessed from the id.

Who pays is the trip's payer preset (one_payer, each_pays_own, sponsor_topup). Switching it re-prices the current
draft quote with the same items, so every line lands on the right wallet, and bumps the trip version so a change
proposed under the old split can't be approved.
"""

from __future__ import annotations

import hashlib
import hmac
from collections import defaultdict
from typing import Any, get_args

from sqlalchemy.orm import Session

from ..config import get_settings
from ..contracts.tools import BuildQuoteIn, QuoteItem
from ..contracts.trip import PayerPreset
from ..copilot.tools import items_of
from ..core import audit
from ..core import models as m
from ..core.money import inr
from ..tools import quote as quote_tool

PRESETS: tuple[str, ...] = get_args(PayerPreset)
PRESET_LABELS = {
    "one_payer": "One payer covers everyone",
    "each_pays_own": "Each household pays its own way",
    "sponsor_topup": "Sponsor pays the base trip, travellers pay their top-ups",
}


class GuestNotFound(LookupError):
    pass


def token_for(kind: str, ident: str) -> str:
    key = get_settings().approval_secret.encode()
    return hmac.new(key, f"guest:{kind}:{ident}".encode(), hashlib.sha256).hexdigest()[:24]


def _resolve(s: Session, token: str) -> tuple[str, m.Household | m.Payer]:
    # Few households per trip and few trips per agency: a scan is fine, and compare_digest keeps it constant-time.
    for h in s.query(m.Household):
        if hmac.compare_digest(token_for("household", h.id), token):
            return "household", h
    for p in s.query(m.Payer):
        if hmac.compare_digest(token_for("payer", p.id), token):
            return "payer", p
    raise GuestNotFound("This link isn't valid. Ask your travel agent for a new one.")


def current_quote(s: Session, trip_id: str) -> m.Quote | None:
    return (s.query(m.Quote).filter(m.Quote.trip_id == trip_id, m.Quote.status.notin_(("superseded", "option")))
            .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())


def sponsors(s: Session, trip_id: str) -> list[m.Payer]:
    """Payers who aren't a household's own wallet: the company, or a host covering other households."""
    own = {h.data.get("payer_id") for h in s.query(m.Household).filter_by(trip_id=trip_id)}
    return [p for p in s.query(m.Payer).filter_by(trip_id=trip_id).order_by(m.Payer.id) if p.id not in own]


def paid_by(s: Session, trip_id: str) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for li in s.query(m.LineItem).filter_by(trip_id=trip_id, kind="payment"):
        out[li.payer_id] += li.amount_paise
    return out


def _line(ln: dict[str, Any], n: int) -> dict[str, Any]:
    return {"product": ln["product"], "description": ln["description"], "travellers": n,
            "amount_paise": ln["amount_paise"], "is_topup": ln["is_topup"], "refundable": ln["refundable"],
            "cancel_by": ln.get("cancel_by")}


def guest_view(s: Session, token: str) -> dict[str, Any]:
    """What a link shows. A household link: its travellers, the lines its own wallet pays, and who covers the
    rest. A sponsor link: every line the sponsor pays. A household with no wallet of its own owes nothing."""
    kind, row = _resolve(s, token)
    trip = s.get(m.Trip, row.trip_id)
    payers = {p.id: p.data["name"] for p in s.query(m.Payer).filter_by(trip_id=row.trip_id)}
    q = current_quote(s, row.trip_id)
    qlines = q.data["lines"] if q else []
    lines, covered_by = [], defaultdict(int)
    if kind == "household":
        wallet = row.data.get("payer_id")
        people = s.query(m.Traveller).filter_by(household_id=row.id).order_by(m.Traveller.id).all()
        ids = {t.id for t in people}
        for ln in qlines:
            mine = [t for t in ln["travellers"] if t in ids]
            if not mine:
                continue
            if wallet and ln["payer_id"] == wallet:
                lines.append(_line(ln, len(mine)))
            else:  # lines are split per payer, so every traveller on this line is billed to the same payer
                covered_by[ln["payer_id"]] += ln["amount_paise"] * len(mine) // max(1, len(ln["travellers"]))
        name = row.data["name"]
        travellers = [{"name": t.data["full_name"], "origin": t.origin,
                       "pax_type": t.data.get("pax_type", "adult"), "notes": t.data.get("notes")} for t in people]
    else:
        wallet = row.id
        lines = [_line(ln, len(ln["travellers"])) for ln in qlines if ln["payer_id"] == wallet]
        name = row.data["name"]
        travellers = []
    owed = sum(x["amount_paise"] for x in lines)
    paid = paid_by(s, row.trip_id).get(wallet, 0) if wallet else 0
    return {
        "kind": kind,
        "name": name,
        "trip": {"name": trip.data["name"], "destination": trip.data["destination"],
                 "start_date": trip.data["start_date"], "end_date": trip.data["end_date"], "status": trip.status,
                 "agency": agency.name if (agency := s.get(m.Agency, trip.agency_id)) else None},
        "payer": payers.get(wallet, wallet) if wallet else None,
        "travellers": travellers,
        "quote_id": q.id if q else None,
        "lines": lines,
        "covered_by": [{"payer": payers.get(p, p), "amount_paise": a} for p, a in covered_by.items() if a],
        "owed_paise": owed,
        "paid_paise": paid,
        "due_paise": max(0, owed - paid),
    }


def pay(s: Session, token: str, amount_paise: int | None = None) -> dict[str, Any]:
    """Record a mock payment from the link's wallet. Defaults to everything still due. No money moves."""
    kind, row = _resolve(s, token)
    view = guest_view(s, token)
    wallet = row.data.get("payer_id") if kind == "household" else row.id
    due = view["due_paise"]
    if not wallet or due <= 0:
        raise ValueError("Nothing is due on this link.")
    amount = due if amount_paise is None else amount_paise
    if amount > due:
        raise ValueError(f"Pay at most {inr(due)}, which is what's due.")
    s.add(m.LineItem(trip_id=row.trip_id, payer_id=wallet, kind="payment", amount_paise=amount,
                     description=f"Mock payment from {view['name']} via guest link"))
    audit.record(s, "guest", "guest.pay", trip_id=row.trip_id, link=kind, payer_id=wallet, amount_paise=amount)
    s.flush()
    return guest_view(s, token)


def guest_links(s: Session, trip_id: str) -> list[dict[str, Any]]:
    """The agent's list of links to send: one per sponsor, then one per household, with what each owes."""
    q = current_quote(s, trip_id)
    paid = paid_by(s, trip_id)
    owed: dict[str, int] = defaultdict(int)
    for ln in (q.data["lines"] if q else []):
        owed[ln["payer_id"]] += ln["amount_paise"]
    out = []
    for p in sponsors(s, trip_id):
        tok = token_for("payer", p.id)
        out.append({"kind": "payer", "name": p.data["name"], "travellers": None, "token": tok,
                    "path": f"/guest/{tok}", "owed_paise": owed.get(p.id, 0), "paid_paise": paid.get(p.id, 0)})
    for h in s.query(m.Household).filter_by(trip_id=trip_id).order_by(m.Household.id):
        statuses = [t.status for t in s.query(m.Traveller).filter_by(household_id=h.id)]
        if statuses and set(statuses) == {"waitlist"}:
            continue  # joining late, not approved yet
        n = statuses.count("active")
        w = h.data.get("payer_id")
        tok = token_for("household", h.id)
        out.append({"kind": "household", "name": h.data["name"], "travellers": n, "token": tok,
                    "path": f"/guest/{tok}", "owed_paise": owed.get(w, 0) if w else 0,
                    "paid_paise": paid.get(w, 0) if w else 0})
    return out


def set_payer_preset(s: Session, trip_id: str, preset: str) -> dict[str, Any]:
    if preset not in PRESETS:
        raise ValueError(f"Unknown preset {preset}. Use one of: {', '.join(PRESETS)}.")
    trip = s.get(m.Trip, trip_id)
    if trip is None:
        raise LookupError(f"No trip {trip_id}")
    before = trip.data["payer_preset"]
    trip.data = {**trip.data, "payer_preset": preset}
    trip.version += 1
    audit.record(s, "agent", "trip.payer_preset", trip_id=trip_id, before=before, after=preset)
    s.flush()
    q = (s.query(m.Quote).filter_by(trip_id=trip_id, status="draft")
         .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())
    if q is None:
        return {"payer_preset": preset, "quote": None}
    items = items_of(q.data)
    args = BuildQuoteIn(trip_id=trip_id, markup_pct=q.data.get("markup_pct", 8.0),
                        items=[QuoteItem(option_id=o, travellers=",".join(t), is_topup=up)
                               for (o, up), t in items.items()])
    new, _ = quote_tool.build(s, args)
    quote_tool.save(s, new)
    return {"payer_preset": preset, "quote": new.model_dump(mode="json")}
