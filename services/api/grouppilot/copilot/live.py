"""Live copilot: a manual Claude tool-use loop over the shared tool registry.

Manual (not the SDK tool runner) because every step is stored and shown on screen, and every call's cost is
metered. Uses adaptive thinking (the model default) with an explicit effort, and server-side fallbacks.
"""

from __future__ import annotations

import json
from typing import Any

import anthropic
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import cost
from ..tools import registry
from .prompt import SYSTEM

MAX_ITERATIONS = 14
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _blocks(content: list[Any]) -> list[dict[str, Any]]:
    """Content blocks as JSON, unchanged (thinking signatures included), so they can be sent back next turn."""
    return [b.to_dict() if hasattr(b, "to_dict") else b for b in content]


def make_client() -> anthropic.Anthropic:
    """The Claude client. Tests replace this with a fake that replays a recorded conversation."""
    return anthropic.Anthropic(api_key=get_settings().anthropic_api_key)


def _noop(event: str, data: dict[str, Any]) -> None:
    pass


def run(s: Session, trip_id: str, history: list[dict[str, Any]], user_text: str,
        on_step: Any, client: anthropic.Anthropic | None = None,
        emit: Any = None) -> tuple[str, list[dict[str, Any]]]:
    """Run one agent turn. Returns the reply text and the new messages to append to the history.

    emit(event, data) reports progress as it happens, for the streaming route: "thinking" before each model
    call, "note" for text the model writes between tool calls, "tool_start" before each tool runs. The finished
    step itself goes through on_step.
    """
    st = get_settings()
    client = client or make_client()
    emit = emit or _noop
    ctx = registry.ToolContext(session=s, actor="copilot", trip_id=trip_id)
    system = [{"type": "text", "text": SYSTEM.format(trip_id=trip_id), "cache_control": {"type": "ephemeral"}}]
    tools = registry.anthropic_tools()
    new: list[dict[str, Any]] = [{"role": "user", "content": [{"type": "text", "text": user_text}]}]
    reply = ""
    for i in range(MAX_ITERATIONS):
        emit("thinking", {"call": i + 1})
        resp = client.beta.messages.create(
            model=st.copilot_model, max_tokens=16000, system=system, tools=tools,
            messages=history + new, output_config={"effort": st.copilot_effort},
            cache_control={"type": "ephemeral"}, betas=[FALLBACK_BETA], fallbacks="default",
        )
        cost.record_call(s, trip_id=trip_id, purpose="copilot", model=resp.model, usage=resp.usage)
        if resp.stop_reason == "refusal":
            reply = "I can't help with that request. Try rephrasing it, or do this step by hand."
            break
        new.append({"role": "assistant", "content": _blocks(resp.content)})
        if resp.stop_reason == "pause_turn":
            continue
        uses = [b for b in resp.content if b.type == "tool_use"]
        text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
        if not uses:
            reply = text if resp.stop_reason != "max_tokens" else text + "\n\n(Reply cut short.)"
            break
        if text:
            emit("note", {"text": text})
        results = []
        for u in uses:
            emit("tool_start", {"tool": u.name, "input": dict(u.input)})
            r = registry.call(ctx, u.name, dict(u.input))
            on_step(u.name, r.summary, r.ok)
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": json.dumps(r.data, default=str),
                            **({} if r.ok else {"is_error": True})})
        new.append({"role": "user", "content": results})
    else:
        reply = "I stopped after too many steps. Tell me which part to pick up."
    return reply, new
