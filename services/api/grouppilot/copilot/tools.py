"""Copilot tools for refine turns: find travellers by name, and revise the draft quote without restating it.

"Move the Delhi group to the Air India flight" and "add a single-room top-up for Priya" are small edits to a
quote that already has a dozen items. Rebuilding it item by item is where a model slips, so revise_quote takes
only the edit, applies it to the current draft's items and re-prices through the same quote builder. Prices still
come only from saved search options.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..contracts.tools import BuildQuoteIn, QuoteItem
from ..core import models as m
from ..core.money import inr
from ..tools import quote as quote_tool
from ..tools.registry import ToolContext, ToolResult, tool

# ---------------------------------------------------------------- find_travellers


class FindTravellersIn(BaseModel):
    trip_id: str
    query: str | None = Field(default=None, description="Part of a name, household or note, e.g. 'Priya' or "
                                                        "'ground-floor'. Leave empty to list everyone.")
    origin: str | None = Field(default=None, description="IATA code to filter by home city, e.g. DEL")


@tool("find_travellers", "Look up travellers on the trip by name, household, note or home city. Returns their "
      "traveller ids (use them in build_quote or revise_quote), household, who pays for them and any notes.",
      "read", FindTravellersIn)
def find_travellers(ctx: ToolContext, args: FindTravellersIn) -> ToolResult:
    s = ctx.session
    hh = {h.id: h.data for h in s.query(m.Household).filter_by(trip_id=args.trip_id)}
    payers = {p.id: p.data["name"] for p in s.query(m.Payer).filter_by(trip_id=args.trip_id)}
    q = (args.query or "").strip().lower()
    out = []
    for t in s.query(m.Traveller).filter_by(trip_id=args.trip_id, status="active").order_by(m.Traveller.id):
        h = hh.get(t.household_id, {})
        hay = " ".join([t.data["full_name"], h.get("name", ""), t.data.get("notes") or ""]).lower()
        if q and q not in hay:
            continue
        if args.origin and t.origin != args.origin.upper():
            continue
        payer = h.get("billed_to") or h.get("payer_id")
        out.append({"id": t.id, "name": t.data["full_name"], "origin": t.origin,
                    "pax_type": t.data.get("pax_type", "adult"), "household": h.get("name"),
                    "household_payer": payers.get(payer, payer), "pays_own": bool(t.data.get("pays_own")),
                    "notes": t.data.get("notes")})
    what = f"'{args.query}'" if args.query else "everyone"
    return ToolResult({"travellers": out, "count": len(out)},
                      f"Found {len(out)} traveller{'s' if len(out) != 1 else ''} for {what}"
                      + (f" from {args.origin.upper()}" if args.origin else ""))


# ---------------------------------------------------------------- revise_quote


class MoveTravellers(BaseModel):
    from_option_id: str = Field(description="The option they are on now, as listed in the draft quote")
    to_option_id: str = Field(description="An option_id from a search in this trip")
    travellers: str = Field(default="all", description='Who moves: "all" (everyone on from_option_id), '
                                                       '"origin:DEL", or comma-separated traveller ids')
    is_topup: bool | None = Field(default=None, description="Set true when the travellers pay this line "
                                                            "themselves (sponsor_topup). Default: keep as is.")


class ReviseQuoteIn(BaseModel):
    trip_id: str
    move: list[MoveTravellers] = Field(default_factory=list, description="Move travellers from one option to "
                                                                         "another, e.g. a group to another flight")
    add: list[QuoteItem] = Field(default_factory=list, description="New items, e.g. a single-room top-up")
    remove_option_ids: list[str] = Field(default_factory=list, description="Drop these options from the quote")
    markup_pct: float | None = Field(default=None, ge=0, le=40, description="Leave empty to keep the markup")


def draft_quote(s: Session, trip_id: str) -> m.Quote | None:
    return (s.query(m.Quote).filter_by(trip_id=trip_id, status="draft")
            .order_by(m.Quote.created_at.desc(), m.Quote.id.desc()).first())


def items_of(quote: dict[str, Any]) -> dict[tuple[str, bool], list[str]]:
    """A quote's lines folded back into items: (option_id, is_topup) -> traveller ids, in line order."""
    items: dict[tuple[str, bool], list[str]] = {}
    for ln in quote["lines"]:
        ids = items.setdefault((ln["option_id"], bool(ln["is_topup"])), [])
        ids.extend(t for t in ln["travellers"] if t not in ids)
    return items


def _pick(s: Session, trip_id: str, ids: list[str], spec: str) -> list[str]:
    spec = (spec or "all").strip()
    if spec == "all":
        return list(ids)
    if spec.startswith("origin:"):
        code = spec.split(":", 1)[1].strip().upper()
        homes = {t.id: t.origin for t in s.query(m.Traveller).filter(m.Traveller.id.in_(ids))}
        return [t for t in ids if homes.get(t) == code]
    wanted = [x.strip() for x in spec.split(",") if x.strip()]
    return [t for t in wanted if t in ids]


def revise(s: Session, args: ReviseQuoteIn) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Apply the edit to the trip's draft quote. Returns (old quote, new quote view, what changed)."""
    row = draft_quote(s, args.trip_id)
    if row is None:
        raise ValueError("There's no draft quote to revise. Plan the trip with build_quote first.")
    old = row.data
    items = items_of(old)
    done: list[str] = []
    names = {t.id: t.data["full_name"] for t in s.query(m.Traveller).filter_by(trip_id=args.trip_id)}

    for mv in args.move:
        src = next((k for k in items if k[0] == mv.from_option_id), None)
        if src is None:
            raise ValueError(f"{mv.from_option_id} isn't in the draft quote. Options in it: "
                             f"{', '.join(sorted({k[0] for k in items}))}.")
        moving = _pick(s, args.trip_id, items[src], mv.travellers)
        if not moving:
            raise ValueError(f"No one matching '{mv.travellers}' is on {mv.from_option_id}.")
        items[src] = [t for t in items[src] if t not in moving]
        if not items[src]:
            del items[src]
        dst = (mv.to_option_id, src[1] if mv.is_topup is None else mv.is_topup)
        items.setdefault(dst, []).extend(t for t in moving if t not in items.get(dst, []))
        who = names.get(moving[0], moving[0]) if len(moving) == 1 else f"{len(moving)} travellers"
        done.append(f"moved {who} from {mv.from_option_id} to {mv.to_option_id}"
                    + (" as a top-up" if dst[1] and not src[1] else ""))

    for opt in args.remove_option_ids:
        gone = [k for k in items if k[0] == opt]
        if not gone:
            raise ValueError(f"{opt} isn't in the draft quote.")
        for k in gone:
            del items[k]
        done.append(f"removed {opt}")

    built = [QuoteItem(option_id=k[0], travellers=",".join(ids), is_topup=k[1]) for k, ids in items.items()]
    for it in args.add:
        built.append(it)
        done.append(f"added {it.option_id} for {it.travellers}" + (" as a top-up" if it.is_topup else ""))
    if not done:
        raise ValueError("Nothing to change: give move, add or remove_option_ids.")

    markup = old.get("markup_pct", 8.0) if args.markup_pct is None else args.markup_pct
    quote, view = quote_tool.build(s, BuildQuoteIn(trip_id=args.trip_id, items=built, markup_pct=markup))
    quote_tool.save(s, quote)
    return old, view, done


def _delta(paise: int) -> str:
    return ("+" if paise >= 0 else "-") + inr(abs(paise))


@tool("revise_quote", "Change the trip's draft quote without restating it: move travellers to another option "
      "(another flight, hotel or room), add items such as a top-up, or remove options. Re-prices everything and "
      "returns the new quote with how the total, per-head price and each payer's share changed. Use this for "
      "refine requests after the first quote.", "read", ReviseQuoteIn)
def revise_quote(ctx: ToolContext, args: ReviseQuoteIn) -> ToolResult:
    old, view, done = revise(ctx.session, args)
    old_by = {b["payer_name"]: b["amount_paise"] for b in old["by_payer"]}
    new_by = {b["payer"]: b["inr"] * 100 for b in view["by_payer"]}
    payer_moves = [{"payer": p, "change_inr": round((new_by.get(p, 0) - old_by.get(p, 0)) / 100)}
                   for p in sorted(set(old_by) | set(new_by))
                   if abs(new_by.get(p, 0) - old_by.get(p, 0)) >= 100]
    total_d = view["total_inr"] * 100 - old["total_paise"]
    head_d = view["per_head_inr"] * 100 - old["per_head_paise"]
    view = {**view, "changes": done, "previous_quote_id": old["id"],
            "total_change_inr": round(total_d / 100), "per_head_change_inr": round(head_d / 100),
            "payer_changes": payer_moves}
    return ToolResult(view, f"Revised quote {view['quote_id']}: {'; '.join(done)}. "
                            f"{inr(view['total_inr'] * 100)} total ({_delta(total_d)}), "
                            f"{inr(view['per_head_inr'] * 100)} a head")
