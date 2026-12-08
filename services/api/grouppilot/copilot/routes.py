"""HTTP routes for the copilot chat panel."""

from __future__ import annotations

import json
import queue
import threading
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core import models as m
from ..core.db import get_session, session_scope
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


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"


_DONE = object()


def stream_turn(trip_id: str, text: str) -> Iterator[str]:
    """Run one turn on a worker thread with its own session, yielding server-sent events as steps happen.

    Events: start {turn_id, mode}; thinking {call}; note {text}; tool_start {tool, input}; step {tool, summary,
    ok}; fallback {reason}; reply {turn_id, mode, reply, steps}; error {detail}. The turn is committed before
    the reply event, so a page that refreshes on reply sees the new quote.
    """
    q: queue.Queue[Any] = queue.Queue()

    def work() -> None:
        try:
            with session_scope() as s:
                out = service.chat(s, trip_id, text, emit=lambda e, d: q.put((e, d)))
            q.put(("reply", out))
        except Exception as e:  # reported to the page; the session has rolled back
            q.put(("error", {"detail": str(e)}))
        finally:
            q.put(_DONE)

    threading.Thread(target=work, name=f"copilot-{trip_id}", daemon=True).start()
    while True:
        item = q.get()
        if item is _DONE:
            return
        yield _sse(*item)


@router.post("/stream")
def post_chat_stream(trip_id: str, body: ChatIn) -> StreamingResponse:
    with session_scope() as s:  # not a dependency: it must close before the stream's worker starts writing
        if s.get(m.Trip, trip_id) is None:
            raise HTTPException(404, f"No trip {trip_id}")
    return StreamingResponse(stream_turn(trip_id, body.text), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
