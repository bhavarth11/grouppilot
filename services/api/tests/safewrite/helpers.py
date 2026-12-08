"""Shared steps for the safe write tests: plan the Zenith trip with the scripted copilot, propose, approve."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from grouppilot.safewrite import execute as ex

TRIP = "trp_zenith_goa"


def no_sleep(monkeypatch) -> None:
    monkeypatch.setattr(ex, "sleep", lambda _s: None)


def propose(api: TestClient, trip: str = TRIP) -> str:
    api.post(f"/trips/{trip}/copilot", json={"text": "Plan this from the brief"})
    r = api.post(f"/trips/{trip}/copilot", json={"text": "Looks good, book it"}).json()
    assert r["steps"][-1]["tool"] == "propose_booking", r
    return r["steps"][-1]["summary"].split()[2]


def approve(api: TestClient, change_id: str) -> str:
    r = api.post(f"/changes/{change_id}/approve", json={"approver": "anjali"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def run(api: TestClient, change_id: str, token: str) -> Any:
    return api.post(f"/changes/{change_id}/execute", json={"token": token})


def ops(api: TestClient, change_id: str) -> list[dict[str, Any]]:
    return api.get(f"/changes/{change_id}").json()["diff"]["ops"]


def build_change(flights: list[tuple[str, str, str, str, str, int]] = (), hotel: tuple | None = None,
                 transfer: tuple | None = None, transfers: list[tuple] = (), trip: str = TRIP) -> str:
    """Search, quote and propose a hand-picked change, as an agent would through the tools.

    flights: (origin, destination, day, flight number like "AI 663", travellers spec, pax)
    hotel:   (hotel name, refundable, rooms[, travellers spec]); Goa, 14 to 16 Jan
    transfer(s): (day, vehicle, pax[, travellers spec]); Goa
    """
    from grouppilot.core import db
    from grouppilot.tools import registry

    with db.session_scope() as s:
        ctx = registry.ToolContext(session=s, actor="agent", trip_id=trip)

        def call(name: str, **args: Any) -> dict[str, Any]:
            r = registry.call(ctx, name, {"trip_id": trip, **args})
            assert r.ok, r.data
            return r.data

        items: list[dict[str, Any]] = []
        for origin, dest, day, number, who, pax in flights:
            out = call("search_flights", origin=origin, destination=dest, date=day, pax=pax)
            opt = next(o for o in out["options"] if o["flight"] == number)
            items.append({"option_id": opt["option_id"], "travellers": who})
        if hotel:
            name, refundable, rooms, *who = hotel
            out = call("search_hotels", city_code="GOA-IN", check_in="2027-01-14", check_out="2027-01-16", rooms=rooms)
            opt = next(o for o in out["options"] if o["hotel"] == name and o["refundable"] is refundable)
            items.append({"option_id": opt["option_id"], "travellers": who[0] if who else "origin:BOM"})
        for day, vehicle, pax, *who in ([transfer] if transfer else []) + list(transfers):
            out = call("search_transfers", city_code="GOA-IN", date=day, pax=pax)
            opt = next(o for o in out["options"] if o["vehicle"] == vehicle)
            items.append({"option_id": opt["option_id"], "travellers": who[0] if who else "origin:BOM"})
        q = call("build_quote", items=items)
        return call("propose_booking", quote_id=q["quote_id"] if "quote_id" in q else q["id"])["change_id"]


# A small Mumbai-only change on a full-service flight: 12 travellers, so two PNRs (9 + 3), each held then ticketed.
FSC_MINI = dict(flights=[("BOM", "GOI", "2027-01-14", "AI 663", "origin:BOM", 12)],
                hotel=("Sea Breeze Resort Candolim", True, 6), transfer=("2027-01-14", "Tempo Traveller, 12 seats", 12))
# The same on a low-cost flight: two PNRs ticketed directly.
LCC_MINI = dict(flights=[("BOM", "GOI", "2027-01-14", "6E 5317", "origin:BOM", 12)],
                hotel=("Sea Breeze Resort Candolim", True, 6), transfer=("2027-01-14", "Tempo Traveller, 12 seats", 12))

# The whole Zenith trip (28 travellers from three cities) on full-service fares where the route has one:
# 6 flights, 8 PNRs, holds then tickets, 14 rooms, a coach each way.
FULL_FSC = dict(
    flights=[("BOM", "GOI", "2027-01-14", "AI 663", "origin:BOM", 12), ("GOI", "BOM", "2027-01-16", "AI 664", "origin:BOM", 12),
             ("BLR", "GOI", "2027-01-14", "AI 541", "origin:BLR", 9), ("GOI", "BLR", "2027-01-16", "IX 2818", "origin:BLR", 9),
             ("DEL", "GOI", "2027-01-14", "AI 883", "origin:DEL", 7), ("GOI", "DEL", "2027-01-16", "AI 884", "origin:DEL", 7)],
    hotel=("Sea Breeze Resort Candolim", True, 14, "all"),
    transfers=[("2027-01-14", "Coach, 35 seats", 28, "all"), ("2027-01-16", "Coach, 35 seats", 28, "all")])


def make(api: TestClient, kind: str, scale: str, **override: Any) -> str:
    """A change to run a scenario on. mini: 12 Mumbai travellers. full: the whole Zenith trip, as the scripted
    copilot plans it (lcc: low-cost, 8 PNRs) or hand-picked on full-service fares (fsc)."""
    if scale == "mini":
        return build_change(**{**(LCC_MINI if kind == "lcc" else FSC_MINI), **override})
    if kind == "lcc" and not override:
        return propose(api)
    return build_change(**{**FULL_FSC, **override})
