"""AI cost meter. Prices are USD per million tokens (Claude API list prices, Nov 2026); the INR figure
uses the fixed demo rate in settings, not a live exchange rate."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from .models import AiCall

# input, output, cache read, cache write (5-minute) per million tokens
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
}


def cost_usd_micros(model: str, inp: int, out: int, cache_read: int = 0, cache_write: int = 0) -> int:
    p_in, p_out, p_cr, p_cw = PRICES.get(model, PRICES["claude-opus-5-5"])
    usd = (inp * p_in + out * p_out + cache_read * p_cr + cache_write * p_cw) / 1_000_000
    return int(round(usd * 1_000_000))


def record_call(s: Session, *, trip_id: str | None, purpose: str, model: str, usage: object) -> int:
    inp = int(getattr(usage, "input_tokens", 0) or 0)
    out = int(getattr(usage, "output_tokens", 0) or 0)
    cr = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    cw = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
    micros = cost_usd_micros(model, inp, out, cr, cw)
    s.add(AiCall(trip_id=trip_id, purpose=purpose, model=model, input_tokens=inp, output_tokens=out,
                 cache_read_tokens=cr, cache_write_tokens=cw, cost_usd_micros=micros))
    return micros


def trip_cost(s: Session, trip_id: str) -> dict[str, float | int]:
    row = s.execute(
        select(func.count(AiCall.id), func.coalesce(func.sum(AiCall.cost_usd_micros), 0),
               func.coalesce(func.sum(AiCall.input_tokens), 0), func.coalesce(func.sum(AiCall.output_tokens), 0))
        .where(AiCall.trip_id == trip_id)
    ).one()
    calls, micros, inp, out = row
    usd = micros / 1_000_000
    return {"calls": calls, "input_tokens": inp, "output_tokens": out, "usd": round(usd, 4),
            "inr": round(usd * get_settings().usd_to_inr, 2)}
