"""Recorded conversations replayed through the live loop with a fake Claude client: no network, no key.

Each recording runs on a fresh mock TBO and both seeded trips, so the tool calls hit the same option ids they
hit when recorded. The plan is graded with copilot.checks: flights land in time and fly home after the last
session, the hotel has the venue the brief asks for, transfers cover every group, and every rupee in the reply
comes from a tool result. Disruption turns are graded on the rebooking they propose, and booking turns on the
proposal. The conversations are listed in copilot/suite.py; rewrite them all with
`python -m grouppilot.copilot.recorder suite record` once a key is set.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from grouppilot.copilot import recorder, suite
from grouppilot.core import models as m
from grouppilot.safewrite import execute as ex

RECORDINGS = sorted((Path(__file__).parent / "recordings").glob("*.json"))
HERO = Path(__file__).parent / "recordings" / "zenith_goa.json"


def test_every_suite_conversation_has_a_recording():
    assert {p.stem for p in RECORDINGS} == {c["name"] for c in suite.CONVERSATIONS}
    assert len(suite.CONVERSATIONS) >= 15


@pytest.mark.parametrize("path", RECORDINGS, ids=lambda p: p.stem)
def test_recording_replays_and_passes_checks(path, session, monkeypatch):
    monkeypatch.setattr(ex, "sleep", lambda _s: None)
    rec = json.loads(path.read_text())
    conv = next(c for c in suite.CONVERSATIONS if c["name"] == path.stem)
    assert rec["trip_id"] == conv["trip_id"]
    assert [t.get("user", t) for t in rec["turns"]] == conv["turns"], "Re-record: the suite changed."
    results = recorder.replay(rec)
    for r in results:
        assert r["mode"] == "live", r["user"]
        assert r["failures"] == [], f"{r['user']}: {r['failures']}"
        assert r["steps"] and all(s["ok"] for s in r["steps"]), r["user"]
    chats = [t for t in rec["turns"] if not recorder.is_action(t)]
    assert [r["reply"] for r in results] == [t["reply"] for t in chats]
    # Every request is the same shape: adaptive thinking (no thinking param), effort, fallbacks, cached prefix.
    for r in results:
        for req in r["requests"]:
            assert "thinking" not in req and req["fallbacks"] == "default"
            assert req["model"] == "claude-opus-5-5" and req["output_config"]["effort"]
            assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    # The copilot never writes: the only changes that moved past "proposed" are the ones approved between turns.
    executed = sum(1 for t in rec["turns"] if t == {"do": "approve_and_execute"})
    assert session.query(m.Change).filter(m.Change.trip_id == rec["trip_id"],
                                          m.Change.status.notin_(["proposed"])).count() == executed


def test_history_is_sent_back_unchanged(session):
    """Later turns send every earlier block back as it was, tool results included, in alternating roles."""
    rec = json.loads(HERO.read_text())
    results = recorder.replay(rec, grade_turns=False)
    last = results[-1]["requests"][0]["messages"]
    roles = [x["role"] for x in last]
    assert roles[0] == "user" and all(a != b or a == "user" for a, b in zip(roles, roles[1:], strict=False))
    sent_tool_uses = [b for x in last if x["role"] == "assistant" for b in x["content"] if b["type"] == "tool_use"]
    recorded = [b for t in rec["turns"][:-1] for r in t["responses"] for b in r["content"] if b["type"] == "tool_use"]
    assert sent_tool_uses == recorded


def test_steps_and_cost_are_stored(session):
    rec = json.loads(HERO.read_text())
    recorder.replay({**rec, "turns": rec["turns"][:1]}, grade_turns=False)
    trip = rec["trip_id"]
    calls = len(rec["turns"][0]["responses"])
    assert session.query(m.AiCall).filter_by(trip_id=trip).count() == calls
    assert session.query(m.CopilotStep).filter_by(trip_id=trip).count() >= 10


def test_grading_catches_a_bad_disruption_reply(session, monkeypatch):
    """A rebooking reply with an invented price, no refund and no approval fails, and says why."""
    monkeypatch.setattr(ex, "sleep", lambda _s: None)
    rec = json.loads((HERO.parent / "zenith_disruption.json").read_text())
    last = rec["turns"][-1]["responses"][-1]["content"][0]
    last["text"] = "6E 2134 is cancelled. I've moved everyone to QP 1402 for ₹99,999."
    rec["turns"][-1]["reply"] = last["text"]
    failures = recorder.replay(rec)[-1]["failures"]
    assert "The reply doesn't explain the refund." in failures
    assert "The reply doesn't say that the rebooking waits for the agent's approval." in failures
    assert "₹99,999 in the reply doesn't come from any tool result." in failures
