"""Builder 1's tools: find flights the airline cancelled, and propose the rebooking. Both are read or
propose only; the rebooking runs through preview, approval and execute like any other change."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..adapters.tbo import get_tbo
from ..core import models as m
from ..core.money import inr
from ..tools.registry import ToolContext, ToolResult, tool
from . import disruption


class FindDisruptionsIn(BaseModel):
    trip_id: str


class ProposeRebookingIn(BaseModel):
    trip_id: str
    choose: dict[str, str] | None = Field(
        default=None,
        description="Optional: {cancelled flight's option_id: replacement option_id} to use another listed option "
                    "instead of the one the rules picked")


@tool("find_disruptions", "Check the trip's booked flights with TBO and list any the airline has cancelled, with "
      "the PNR and the travellers on it. Read only.", "read", FindDisruptionsIn)
def find_disruptions(ctx: ToolContext, args: FindDisruptionsIn) -> ToolResult:
    hits = disruption.affected_bookings(ctx.session, args.trip_id)
    affected = []
    for b, _it in hits:
        opt = ctx.session.query(m.SearchOption).filter_by(trip_id=args.trip_id, option_id=b.data["option_id"]).one()
        o = opt.data
        affected.append({"booking_id": b.id, "pnr": b.data["pnr"], "flight": o["flight_number"],
                         "route": f'{o["origin"]}-{o["destination"]}', "date": str(o["departs_at"])[:10],
                         "status": b.status, "travellers": b.data.get("travellers") or [],
                         "cancelled_option_id": b.data["option_id"]})
    n = sum(len(a["travellers"]) for a in affected)
    return ToolResult({"affected": affected, "count": len(affected)},
                      f"{len(affected)} PNR{'' if len(affected) == 1 else 's'} on cancelled flights ({n} travellers)" if affected
                      else "No booked flight has been cancelled")


@tool("propose_rebooking", "After an airline cancels a flight: propose one change that refunds the cancelled "
      "tickets (no charge), rebooks the same travellers on the best flight the same day (or the next), keeps the "
      "hotel and transfers, and shows each payer's refund and new fare. Nothing is booked until the agent approves "
      "it in GroupPilot. Pass `choose` to use another listed flight.", "propose", ProposeRebookingIn)
def propose_rebooking(ctx: ToolContext, args: ProposeRebookingIn) -> ToolResult:
    get_tbo()  # fail early and clearly if the adapter is not configured
    proposer = ctx.actor if ctx.actor in ("copilot", "agent", "bot") else "system"
    try:
        out = disruption.propose_rebook(ctx.session, args.trip_id, args.choose, proposed_by=proposer)
    except disruption.NoDisruption as e:
        return ToolResult({"error": str(e)}, str(e), ok=False)
    d = out["change"]
    flights = [{"cancelled_option_id": k, **v} for k, v in out["options"].items()]
    return ToolResult(
        {"change_id": d.change_id, "summary": d.summary, "total_charge_inr": round(d.total_charge_paise / 100),
         "total_refund_inr": round(d.total_refund_paise / 100), "net_by_payer": out["net_by_payer"],
         "flights": flights,
         "steps": [f"{o.seq}. {o.params.get('label', o.op)}" + ("" if o.reversible else " (can't be undone)")
                   for o in d.ops],
         "after": d.after, "status": "proposed: waiting for the agent's approval in GroupPilot"},
        f"Proposed rebooking {d.change_id}: {inr(d.total_charge_paise)} new fares, "
        f"{inr(d.total_refund_paise)} refunds; waiting for approval",
    )


class CompareMovesIn(BaseModel):
    trip_id: str
    shift_days: list[int] | None = Field(default=None, description="Optional: only these shifts, in days later")


class ProposeMoveIn(BaseModel):
    trip_id: str
    quote_id: str = Field(description="The option's quote_id from compare_trip_moves")
    add_experiences: list[str] = Field(default_factory=list, description="Optional: option_ids from that option's "
                                                                         "things_to_do to book for everyone")


def round_inr(paise: int) -> int:
    """Whole rupees, half up, matching how the UI shows them."""
    return (paise + 50) // 100 if paise >= 0 else -((-paise + 50) // 100)


def _inr(paise: int) -> str:
    return inr(paise) if paise >= 0 else f"-{inr(-paise)}"


@tool("compare_trip_moves", "When a booked trip's plans change (new dates, another hotel): ask TBO what cancelling "
      "today's bookings costs, search the new dates, and compare the options side by side with cancellation "
      "charges, price difference, the extra the client pays and the new per-head price. Read only: nothing is "
      "booked or cancelled.", "read", CompareMovesIn)
def compare_trip_moves(ctx: ToolContext, args: CompareMovesIn) -> ToolResult:
    from . import replan

    try:
        out = replan.compare(ctx.session, args.trip_id, args.shift_days)
    except replan.NothingBooked as e:
        return ToolResult({"error": str(e)}, str(e), ok=False)
    view = {
        "current": {**out["current"], "paid_inr": round_inr(out["current"]["paid_paise"])},
        "cancellation_inr": round_inr(out["cancellation"]["charge_paise"]),
        "cancellation_lines": [{"what": x["what"], "charge_inr": round_inr(x["charge_paise"]), "source": x["source"]}
                               for x in out["cancellation"]["lines"]],
        "options": [{"n": o["n"], "quote_id": o["quote_id"], "dates": f'{o["start"]} to {o["end"]}',
                     "hotel": o["hotel"], "same_hotel": o["same_hotel"], "new_total_inr": round_inr(o["total_paise"]),
                     "price_diff_inr": round_inr(o["price_diff_paise"]), "extra_inr": round_inr(o["extra_paise"]),
                     "per_head_inr": round_inr(o["per_head_after_paise"]), "late_groups": o["late_groups"],
                     "things_to_do": [{"option_id": e["option_id"], "name": e["name"], "included": e["included"],
                                       "per_head_inr": round_inr(e["per_head_paise"])} for e in o["things_to_do"]],
                     "experiences_lost": o["lost_experiences"]}
                    for o in out["options"]],
    }
    return ToolResult(view, f"Compared {len(out['options'])} ways to move the trip; cancelling today costs "
                            f"{inr(out['cancellation']['charge_paise'])}")


@tool("propose_trip_move", "Propose moving the booked trip to one compared option: books the new flights, hotel "
      "and transfers first, then cancels the old bookings with TBO, then moves the trip's dates. Shows each payer's "
      "refund, new charges and the cancellation charges. Nothing changes until the agent approves it in "
      "GroupPilot.", "propose", ProposeMoveIn)
def propose_trip_move(ctx: ToolContext, args: ProposeMoveIn) -> ToolResult:
    from . import replan

    proposer = ctx.actor if ctx.actor in ("copilot", "agent", "bot") else "system"
    out = replan.propose_move(ctx.session, args.trip_id, args.quote_id, proposed_by=proposer,
                              add_experiences=args.add_experiences)
    d = out["change"]
    return ToolResult(
        {"change_id": d.change_id, "summary": d.summary, "total_charge_inr": d.total_charge_paise // 100,
         "total_refund_inr": d.total_refund_paise // 100, "net_inr": out["net_paise"] // 100,
         "cancellation_inr": out["cancellation_paise"] // 100,
         "steps": [f"{o.seq}. {o.params.get('label', o.op)}" + ("" if o.reversible else " (can't be undone)")
                   for o in d.ops],
         "status": "proposed: waiting for the agent's approval in GroupPilot"},
        f"Proposed {d.change_id}: {_inr(out['net_paise'])} net to pay; waiting for approval",
    )


class CancelTripIn(BaseModel):
    trip_id: str


class DropTravellersIn(BaseModel):
    trip_id: str
    traveller_ids: list[str] = Field(description="Ids of the travellers who are no longer coming")


class NameCorrectionIn(BaseModel):
    trip_id: str
    traveller_id: str
    new_name: str = Field(description="Full name exactly as on the traveller's ID")


def _proposal(out: dict, **extra: object) -> ToolResult:
    d, net = out["change"], out["net_paise"]
    money = f"{inr(net)} net to pay" if net > 0 else f"{inr(-net)} comes back" if net < 0 else "no charge from us"
    return ToolResult(
        {"change_id": d.change_id, "summary": d.summary, "total_charge_inr": round_inr(d.total_charge_paise),
         "total_refund_inr": round_inr(d.total_refund_paise), "net_inr": round_inr(net), **extra,
         "steps": [f"{o.seq}. {o.params.get('label', o.op)}" + ("" if o.reversible else " (can't be undone)")
                   for o in d.ops],
         "after": d.after, "status": "proposed: waiting for the agent's approval in GroupPilot"},
        f"Proposed {d.change_id}: {money}; waiting for approval")


def _proposer(ctx: ToolContext) -> str:
    return ctx.actor if ctx.actor in ("copilot", "agent", "bot") else "system"


@tool("propose_calling_off_trip", "Propose cancelling a whole booked trip: asks TBO what each ticket, room and transfer "
      "costs to cancel today, and shows what each payer gets back. Nothing is cancelled until the agent approves it "
      "in GroupPilot.", "propose", CancelTripIn)
def propose_calling_off_trip(ctx: ToolContext, args: CancelTripIn) -> ToolResult:
    from . import aftercare

    out = aftercare.propose_cancel_trip(ctx.session, args.trip_id, _proposer(ctx))
    by: dict[str, int] = {}
    for x in out["costs"]["lines"]:
        by[x["product"]] = by.get(x["product"], 0) + x["charge_paise"]
    return _proposal(out, paid_inr=round_inr(out["paid_paise"]),
                     cancellation_inr=round_inr(out["costs"]["charge_paise"]),
                     charges_by_product_inr={k: round_inr(v) for k, v in by.items()})


@tool("propose_drop_travellers", "Propose taking travellers off a booked trip: cancels only their tickets with the "
      "airline, books fewer rooms if the hotel is still free to cancel, and works out each payer's refund. Nothing "
      "changes until the agent approves it in GroupPilot.", "propose", DropTravellersIn)
def propose_drop_travellers(ctx: ToolContext, args: DropTravellersIn) -> ToolResult:
    from . import aftercare

    out = aftercare.propose_drop(ctx.session, args.trip_id, args.traveller_ids, _proposer(ctx))
    return _proposal(out, leaving=out["names"], travellers_after=out["heads"], tickets_cancelled=out["seats"],
                     cancellation_inr=round_inr(out["air_charge_paise"]), rooms=out["rooms"],
                     new_total_inr=round_inr(out["new_total_paise"]))


@tool("propose_name_correction", "Propose correcting a traveller's name on a booked trip: asks the airline to reissue "
      "each of their tickets (the airline decides, and sets any fee) and corrects our record. Nothing is sent until "
      "the agent approves it in GroupPilot.", "propose", NameCorrectionIn)
def propose_name_correction(ctx: ToolContext, args: NameCorrectionIn) -> ToolResult:
    from . import aftercare

    out = aftercare.propose_name_correction(ctx.session, args.trip_id, args.traveller_id, args.new_name, _proposer(ctx))
    return _proposal(out, old_name=out["old_name"], new_name=out["new_name"], tickets=out["tickets"])


class AddExperienceIn(BaseModel):
    trip_id: str
    option_ids: list[str] = Field(min_length=1, description="option_ids from search_experiences")


@tool("propose_experience", "Propose adding experiences (a boat trip, a group dinner) for everyone on a booked trip. "
      "Shows who pays what and the new per-head price. Nothing is booked until the agent approves it in GroupPilot.",
      "propose", AddExperienceIn)
def propose_experience(ctx: ToolContext, args: AddExperienceIn) -> ToolResult:
    from . import aftercare

    out = aftercare.propose_experience(ctx.session, args.trip_id, args.option_ids, _proposer(ctx))
    return _proposal(out, adding=out["names"], per_head_inr=round_inr(out["per_head_paise"]),
                     new_total_inr=round_inr(out["new_total_paise"]),
                     new_per_head_inr=round_inr(out["new_per_head_paise"]))


class JoinIn(BaseModel):
    trip_id: str
    names: list[str] = Field(min_length=1, max_length=20, description="Full names as on their ID, adults only")
    origin: str = Field(description="IATA code of the city they fly from, e.g. BOM")


@tool("propose_join_travellers", "Propose adding people who join a booked trip late: seats on their city's group "
      "flights at today's fare, a room and a transfer if the group's are full. Nobody else's bookings change. "
      "Nothing is booked until the agent approves it in GroupPilot.", "propose", JoinIn)
def propose_join_travellers(ctx: ToolContext, args: JoinIn) -> ToolResult:
    from . import aftercare

    out = aftercare.propose_join(ctx.session, args.trip_id, args.names, args.origin.upper(), _proposer(ctx))
    return _proposal(out, joining=out["names"], travellers_after=out["heads"], same_flights=out["same_flights"],
                     flights=[f"{f['flight']} {f['departs']} to {f['arrives']}" for f in out["flights"]],
                     room=out["room"], own_transfers=out["own_transfers"], payers=out["payers"],
                     per_head_inr=round_inr(out["per_head_paise"]), new_total_inr=round_inr(out["new_total_paise"]),
                     new_per_head_inr=round_inr(out["new_per_head_paise"]))
