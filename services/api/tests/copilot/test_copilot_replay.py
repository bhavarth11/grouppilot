"""Recorded conversations replayed through the live loop with a fake Claude client: no network, no key.

Each recording runs on a fresh mock TBO and both seeded trips, so the tool calls hit the same option ids they
hit when recorded. The plan is graded with copilot.checks: flights land in time and fly home after the last
session, the hotel has the venue the brief asks for, transfers cover every group, and every rupee in the reply
comes from a tool result.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from grouppilot.copilot import recorder
from grouppilot.core import models as m

RECORDINGS = sorted((Path(__file__).parent / "recordings").glob("*.json"))


@pytest.mark.parametrize("path", RECORDINGS, ids=lambda p: p.stem)
def test_recording_replays_and_passes_checks(path, session):
    rec = json.loads(path.read_text())
    results = recorder.replay(rec)
    for r in results:
        assert r["mode"] == "live", r["user"]
        assert r["failures"] == [], f"{r['user']}: {r['failures']}"
        assert r["steps"] and all(s["ok"] for s in r["steps"]), r["user"]
    assert [r["reply"] for r in results] == [t["reply"] for t in rec["turns"]]
    # Every request is the same shape: adaptive thinking (no thinking param), effort, fallbacks, cached prefix.
    for r in results:
        for req in r["requests"]:
            assert "thinking" not in req and req["fallbacks"] == "default"
            assert req["model"] == "claude-opus-5-5" and req["output_config"]["effort"]
            assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert results[-1]["steps"][-1]["tool"] == "propose_booking"


def test_history_is_sent_back_unchanged(session):
    """Later turns send every earlier block back as it was, tool results included, in alternating roles."""
    rec = json.loads(RECORDINGS[0].read_text())
    results = recorder.replay(rec, grade_turns=False)
    last = results[-1]["requests"][0]["messages"]
    roles = [x["role"] for x in last]
    assert roles[0] == "user" and all(a != b or a == "user" for a, b in zip(roles, roles[1:], strict=False))
    sent_tool_uses = [b for x in last if x["role"] == "assistant" for b in x["content"] if b["type"] == "tool_use"]
    recorded = [b for t in rec["turns"][:-1] for r in t["responses"] for b in r["content"] if b["type"] == "tool_use"]
    assert sent_tool_uses == recorded


def test_steps_and_cost_are_stored(session):
    rec = json.loads(RECORDINGS[0].read_text())
    recorder.replay({**rec, "turns": rec["turns"][:1]}, grade_turns=False)
    trip = rec["trip_id"]
    calls = len(rec["turns"][0]["responses"])
    assert session.query(m.AiCall).filter_by(trip_id=trip).count() == calls
    assert session.query(m.CopilotStep).filter_by(trip_id=trip).count() >= 10
