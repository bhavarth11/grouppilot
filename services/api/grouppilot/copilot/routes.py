"""HTTP routes for the copilot chat panel."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import models as m
from ..core.db import get_session
from . import service

router = APIRouter(prefix="/trips/{trip_id}/copilot", tags=["copilot"])


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


@router.post("")
def post_chat(trip_id: str, body: ChatIn, s: Session = Depends(get_session)) -> dict[str, Any]:
    try:
        return service.chat(s, trip_id, body.text)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.get("")
def get_chat(trip_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    steps = (s.query(m.CopilotStep).filter_by(trip_id=trip_id).order_by(m.CopilotStep.id).all())
    return {"mode": service.mode(), "messages": service.transcript(s, trip_id),
            "steps": [{"turn_id": x.turn_id, "tool": x.tool, "summary": x.summary, "ok": bool(x.ok)} for x in steps]}
