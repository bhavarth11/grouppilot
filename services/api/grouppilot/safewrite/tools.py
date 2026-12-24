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
                     "per_head_inr": round_inr(o["per_head_after_paise"]), "late_groups": o["late_groups"]}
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
    out = replan.propose_move(ctx.session, args.trip_id, args.quote_id, proposed_by=proposer)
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
