"""Copilot entry point: picks live or scripted, stores the conversation and on-screen steps."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import audit
from ..core import models as m
from . import live, scripted


def mode() -> str:
    st = get_settings()
    if st.copilot_mode in ("live", "scripted"):
        return st.copilot_mode
    return "live" if st.anthropic_api_key else "scripted"


def history(s: Session, trip_id: str) -> list[dict[str, Any]]:
    rows = s.query(m.CopilotMessage).filter_by(trip_id=trip_id).order_by(m.CopilotMessage.id).all()
    return [{"role": r.role, "content": r.content} for r in rows]


def chat(s: Session, trip_id: str, text: str, client: Any = None) -> dict[str, Any]:
    if s.get(m.Trip, trip_id) is None:
        raise ValueError(f"No trip {trip_id}")
    turn_id = f"turn_{uuid.uuid4().hex[:10]}"
    steps: list[dict[str, Any]] = []

    def on_step(tool: str, summary: str, ok: bool) -> None:
        steps.append({"tool": tool, "summary": summary, "ok": ok})
        s.add(m.CopilotStep(trip_id=trip_id, turn_id=turn_id, tool=tool, summary=summary, ok=int(ok)))
        s.flush()

    used = mode()
    audit.record(s, "agent", "copilot.message", trip_id=trip_id, mode=used)
    if used == "live":
        reply, new = live.run(s, trip_id, history(s, trip_id), text, on_step, client=client)
        for msg in new:
            s.add(m.CopilotMessage(trip_id=trip_id, role=msg["role"], content=msg["content"]))
    else:
        reply = scripted.run(s, trip_id, text, on_step)
        s.add(m.CopilotMessage(trip_id=trip_id, role="user", content=[{"type": "text", "text": text}]))
        s.add(m.CopilotMessage(trip_id=trip_id, role="assistant", content=[{"type": "text", "text": reply}]))
    s.flush()
    return {"turn_id": turn_id, "mode": used, "reply": reply, "steps": steps}


def transcript(s: Session, trip_id: str) -> list[dict[str, Any]]:
    """What the chat panel shows: user text and assistant text only, with each turn's steps."""
    out = []
    for r in s.query(m.CopilotMessage).filter_by(trip_id=trip_id).order_by(m.CopilotMessage.id):
        text = "\n".join(b.get("text", "") for b in r.content if isinstance(b, dict) and b.get("type") == "text")
        if text.strip():
            out.append({"role": r.role, "text": text, "at": r.created_at})
    return out
