"""The streaming route sends each step as it happens, then the reply, and commits the turn before the reply."""

from __future__ import annotations

import json
from pathlib import Path

import anthropic
import httpx2 as httpx
import pytest

from grouppilot.config import get_settings
from grouppilot.copilot import live, recorder

TRIP = "trp_zenith_goa"


def events(api, text, trip=TRIP):
    out = []
    with api.stream("POST", f"/trips/{trip}/copilot/stream", json={"text": text}) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        event = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                out.append((event, json.loads(line[6:])))
    return out


def test_scripted_stream(api):
    ev = events(api, "Plan this from the brief")
    kinds = [e for e, _ in ev]
    assert kinds[0] == "start" and kinds[-1] == "reply" and kinds.count("step") == 15
    reply = ev[-1][1]
    assert reply["mode"] == "scripted" and reply["reply"].startswith("Quote ready")
    assert [d for e, d in ev if e == "step"] == reply["steps"]
    # Committed before the reply event: the quote and the chat are already readable.
    assert api.get(f"/trips/{TRIP}/quote").json()["total_paise"] > 0
    assert len(api.get(f"/trips/{TRIP}/copilot").json()["steps"]) == 15


def test_live_stream_shows_tools_before_they_finish(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "copilot_mode", "live")
    rec = json.loads((Path(__file__).parent / "recordings" / "zenith_goa.json").read_text())
    monkeypatch.setattr(live, "make_client", lambda: recorder.ReplayClient(rec["turns"][0]["responses"]))
    ev = events(api, "Plan this from the brief")
    kinds = [e for e, _ in ev]
    assert kinds[:3] == ["start", "thinking", "tool_start"] and kinds[-1] == "reply"
    assert kinds.count("tool_start") == kinds.count("step") == 15
    first = kinds.index("tool_start")
    assert ev[first][1]["tool"] == "get_trip" and kinds[first + 1] == "step"
    assert ev[-1][1]["mode"] == "live" and ev[-1][1]["reply"] == rec["turns"][0]["reply"]


def test_live_failure_finishes_scripted(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "copilot_mode", "live")

    class Down:
        def __init__(self):
            req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
            self.beta = recorder.Obj(messages=recorder.Obj(create=lambda **kw: (_ for _ in ()).throw(
                anthropic.APIConnectionError(request=req))))

    monkeypatch.setattr(live, "make_client", Down)
    ev = events(api, "Plan this from the brief")
    kinds = [e for e, _ in ev]
    assert "fallback" in kinds and kinds[-1] == "reply"
    assert ev[-1][1]["mode"] == "scripted" and ev[-1][1]["reply"].startswith("Quote ready")


@pytest.mark.parametrize("trip", ["trp_nope"])
def test_unknown_trip(api, trip):
    assert api.post(f"/trips/{trip}/copilot/stream", json={"text": "hi"}).status_code == 404
