"""Demo controls for the guided walkthrough: reset the demo, and pass failure switches through to the mock TBO.

Only served while TBO_MODE is "mock". They call the mock's own /sim endpoints through the TBO adapter's HTTP
client, so the web page never needs to know where the mock runs (separate port locally, in-process on Vercel).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..adapters.tbo import get_tbo
from ..config import get_settings
from ..core import seed
from ..core.policy import reload_policy

router = APIRouter(prefix="/demo", tags=["demo"])


def _sim(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    st = get_settings()
    if st.tbo_mode != "mock":
        raise HTTPException(404, "Demo controls exist only with the mock TBO")
    tbo = get_tbo()
    url = f"{st.tbo_air_base_url}/sim{path}"
    r = tbo.http.post(url, json=body or {}) if method == "POST" else tbo.http.get(url)
    r.raise_for_status()
    return r.json()


class FailIn(BaseModel):
    endpoint: str  # e.g. "Air.Ticket", "Hotel.Book"
    mode: str  # error | timeout_after_commit | price_move | sold_out
    times: int = 1
    amount: int = 0


class FlightIn(BaseModel):
    airline: str
    number: str
    date: str  # YYYY-MM-DD


@router.get("/state")
def state() -> dict[str, Any]:
    return _sim("GET", "/state")


@router.post("/reset")
def reset() -> dict[str, Any]:
    """Back to the start of the story: both seeded trips reloaded, the mock's bookings and switches cleared."""
    mock = _sim("POST", "/reset")
    reload_policy()  # the kill switch is flipped in memory, so a fresh read turns it off again
    trips = seed.load_all()
    return {"ok": True, "trips": trips, "now": mock.get("now")}


@router.post("/fail-next")
def fail_next(body: FailIn) -> dict[str, Any]:
    return _sim("POST", "/fail-next", body.model_dump())


@router.post("/cancel-flight")
def cancel_flight(body: FlightIn) -> dict[str, Any]:
    return _sim("POST", "/cancel-flight", body.model_dump())
