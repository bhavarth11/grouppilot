"""Record, replay and grade copilot conversations.

A recording is every Claude response of a conversation, saved as JSON. The tests replay recordings through the
real live loop with a fake client (no network, no key), so the tool calls, steps, quotes and replies are checked
exactly as they ran. Recordings come from two places:

    # a live run (needs ANTHROPIC_API_KEY): records Claude's real responses and grades the plan
    uv run python -m grouppilot.copilot.recorder record trp_zenith_goa \\
        "Plan this from the brief" "Move the Delhi group to the Air India flight" --out zenith.json

    # no key: the scripted copilot's tool calls, written as if Claude had made them
    uv run python -m grouppilot.copilot.recorder synthesize trp_zenith_goa "Plan this from the brief" --out x.json

    # replay a recording against a fresh mock and grade it
    uv run python -m grouppilot.copilot.recorder grade zenith.json

    # the regression suite in copilot/suite.py: fifteen conversations, written to tests/copilot/recordings/
    uv run python -m grouppilot.copilot.recorder suite record            # live, needs the key
    uv run python -m grouppilot.copilot.recorder suite synthesize        # scripted, no key
    uv run python -m grouppilot.copilot.recorder suite grade zenith_disruption

Each run starts from a fresh SQLite database, both seeded trips and a fresh in-process mock TBO, so option ids
(F1, H1, T1...) come out the same every time and a recording replays exactly.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..core import models as m

RECORDINGS = Path(__file__).resolve().parents[2] / "tests" / "copilot" / "recordings"

# ---------------------------------------------------------------- fake responses


class Block:
    """A content block that looks like the SDK's: attribute access plus to_dict()."""

    def __init__(self, data: dict[str, Any]):
        self._data = data
        for k, v in data.items():
            setattr(self, k, v)

    def to_dict(self) -> dict[str, Any]:
        return dict(self._data)


class Obj:
    def __init__(self, **kw: Any):
        self.__dict__.update(kw)


def as_response(r: dict[str, Any]) -> Obj:
    u = r.get("usage") or {}
    usage = Obj(input_tokens=u.get("input_tokens", 0), output_tokens=u.get("output_tokens", 0),
                cache_read_input_tokens=u.get("cache_read_input_tokens", 0),
                cache_creation_input_tokens=u.get("cache_creation_input_tokens", 0))
    return Obj(stop_reason=r["stop_reason"], content=[Block(b) for b in r["content"]], usage=usage,
               model=r.get("model", "claude-opus-5-5"), stop_details=r.get("stop_details"))


# Quote and change ids are random, so a replay swaps each recorded id for the latest one of its kind that the
# tools returned in this run, the way the model would have copied it from the tool result.
IDS = re.compile(r"\b(q|chg)_[0-9a-f]{10}\b")


def _swap_ids(x: Any, latest: dict[str, str]) -> Any:
    if isinstance(x, str):
        return IDS.sub(lambda mt: latest.get(mt.group(1), mt.group(0)), x)
    if isinstance(x, list):
        return [_swap_ids(v, latest) for v in x]
    if isinstance(x, dict):
        return {k: _swap_ids(v, latest) for k, v in x.items()}
    return x


class ReplayClient:
    """Stands in for anthropic.Anthropic: returns recorded responses in order and keeps every request."""

    def __init__(self, responses: list[dict[str, Any]]):
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.beta = Obj(messages=Obj(create=self._create))

    def _create(self, **kw: Any) -> Obj:
        self.requests.append(kw)
        if not self.responses:
            raise AssertionError("The copilot asked Claude for more responses than the recording has.")
        latest: dict[str, str] = {}
        for mt in IDS.finditer(json.dumps(kw["messages"], default=str)):
            latest[mt.group(1)] = mt.group(0)
        resp = self.responses.pop(0)
        return as_response({**resp, "content": _swap_ids(resp["content"], latest)})


class RecordingClient:
    """Wraps the real client and keeps each response as JSON."""

    def __init__(self, real: Any):
        self.real = real
        self.responses: list[dict[str, Any]] = []
        self.beta = Obj(messages=Obj(create=self._create))

    def _create(self, **kw: Any) -> Any:
        resp = self.real.beta.messages.create(**kw)
        self.responses.append(resp.to_dict())
        return resp


# ---------------------------------------------------------------- a fresh world


def fresh_world(db_url: str | None = None) -> None:
    """Fresh database with both seeded trips, and a fresh in-process mock TBO. Same setup as the tests."""
    from fastapi.testclient import TestClient

    from tbo_mock.app import app as mock_app
    from tbo_mock.state import STATE

    from ..adapters.tbo import TboClient, set_tbo
    from ..core import db, seed
    from ..core.policy import reload_policy
    from ..tools import registry

    url = db_url or f"sqlite:///{tempfile.mkdtemp(prefix='gp-rec-')}/rec.db"
    db.reset_engine(url)
    from ..core import models  # noqa: F401

    db.Base.metadata.drop_all(db.engine())
    seed.load_all()
    STATE.reset()
    set_tbo(TboClient(http=TestClient(mock_app)))
    reload_policy()
    registry.load_all()


def tool_results(s: Session, trip_id: str) -> list[Any]:
    """Every tool result the copilot has seen in this trip's conversation, parsed."""
    out = []
    for row in s.query(m.CopilotMessage).filter_by(trip_id=trip_id, role="user"):
        for b in row.content:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                try:
                    out.append(json.loads(b["content"]))
                except (TypeError, ValueError):
                    out.append(b["content"])
    return out


# ---------------------------------------------------------------- things that happen between turns


def is_action(turn: Any) -> bool:
    return isinstance(turn, dict) and "do" in turn


def do_action(trip_id: str, action: dict[str, Any]) -> dict[str, Any]:
    """Run a step that happens outside the chat (see copilot/suite.py) and return it as stored in a recording."""
    from ..core import db

    if action["do"] == "approve_and_execute":
        from ..safewrite.approve import approve
        from ..safewrite.execute import execute

        with db.session_scope() as s:
            ch = (s.query(m.Change).filter_by(trip_id=trip_id, status="proposed")
                  .order_by(m.Change.created_at.desc()).first())
            if ch is None:
                raise RuntimeError("Nothing to approve: the conversation didn't propose a change.")
            change_id, token = ch.id, approve(s, ch.id, "agent").token
        with db.session_scope() as s:
            status = execute(s, change_id, token)["status"]
        if status != "done":
            raise RuntimeError(f"Change {change_id} executed as {status}, not done.")
        return {"do": "approve_and_execute"}
    if action["do"] == "cancel_flight":
        from ..adapters.tbo import get_tbo

        tbo = get_tbo()
        body = {k: action[k] for k in ("airline", "number", "date")}
        r = tbo.http.post(f"{tbo.s.tbo_air_base_url}/sim/cancel-flight", json=body)
        r.raise_for_status()
        if not r.json().get("affected_booking_ids"):
            raise RuntimeError(f"Cancelling {body} hit no booking on this trip.")
        return {"do": "cancel_flight", **body}
    raise ValueError(f"Unknown action {action['do']!r}")


# ---------------------------------------------------------------- synthesize from the scripted copilot

SOLO = {"get_trip", "build_quote", "revise_quote", "propose_booking", "find_travellers"}


def synthesize(trip_id: str, messages: list[Any]) -> dict[str, Any]:
    """Run the scripted copilot and write its tool calls as Claude responses: one response per dependent step,
    independent searches batched into one response, then the scripted reply as the final text."""
    from ..core import db
    from ..tools import registry
    from . import scripted

    fresh_world()
    turns = []
    real_call = registry.call
    depth: list[str] = []
    n = 0
    for text in messages:
        if is_action(text):
            turns.append(do_action(trip_id, text))
            continue
        calls: list[tuple[str, dict[str, Any]]] = []

        def spy(ctx: Any, name: str, args: dict[str, Any], calls: list[Any] = calls) -> Any:
            # Only the copilot's own calls: a tool that calls another tool inside (propose_rebooking searches
            # flights) is still one call to Claude.
            if not depth:
                calls.append((name, json.loads(json.dumps(args, default=str))))
            depth.append(name)
            try:
                return real_call(ctx, name, args)
            finally:
                depth.pop()

        registry.call = spy
        try:
            with db.session_scope() as s:
                reply = scripted.run(s, trip_id, text, lambda *a: None)
        finally:
            registry.call = real_call
        groups: list[list[tuple[str, dict[str, Any]]]] = []
        for c in calls:
            if groups and c[0] not in SOLO and groups[-1][-1][0] not in SOLO:
                groups[-1].append(c)
            else:
                groups.append([c])
        responses = []
        for g in groups:
            blocks = []
            for name, args in g:
                n += 1
                blocks.append({"type": "tool_use", "id": f"toolu_synth_{n:03d}", "name": name, "input": args})
            responses.append({"stop_reason": "tool_use", "content": blocks, "model": "claude-opus-5-5",
                              "usage": {"input_tokens": 0, "output_tokens": 0}})
        responses.append({"stop_reason": "end_turn", "content": [{"type": "text", "text": reply}],
                          "model": "claude-opus-5-5", "usage": {"input_tokens": 0, "output_tokens": 0}})
        turns.append({"user": text, "responses": responses, "reply": reply})
    return {"trip_id": trip_id, "source": "synthesized from the scripted copilot (no model)",
            "recorded_at": datetime.now().isoformat(timespec="seconds"), "turns": turns}


# ---------------------------------------------------------------- record live, replay, grade


def record(trip_id: str, messages: list[Any]) -> dict[str, Any]:
    from ..config import get_settings
    from ..core import db
    from . import live, service

    st = get_settings()
    if not st.anthropic_api_key:
        raise SystemExit("Set ANTHROPIC_API_KEY to record a live conversation.")
    st.copilot_mode = "live"
    fresh_world()
    turns = []
    for text in messages:
        if is_action(text):
            turns.append(do_action(trip_id, text))
            continue
        rec = RecordingClient(live.make_client())
        with db.session_scope() as s:
            out = service.chat(s, trip_id, text, client=rec)
        print(f"\n>> {text}\n" + "\n".join(f"  - {x['summary']}" for x in out["steps"]) + f"\n{out['reply']}")
        turns.append({"user": text, "responses": rec.responses, "reply": out["reply"]})
    return {"trip_id": trip_id, "source": f"live {st.copilot_model}, effort {st.copilot_effort}",
            "recorded_at": datetime.now().isoformat(timespec="seconds"), "turns": turns}


def replay(recording: dict[str, Any], grade_turns: bool = True) -> list[dict[str, Any]]:
    """Replay a recording through the live loop on a fresh world. Returns each chat turn's output and failures;
    actions between turns (approve and execute, an airline cancellation) run again as they did when recorded."""
    from ..config import get_settings
    from ..core import db
    from . import checks, service

    get_settings().copilot_mode = "live"
    trip_id = recording["trip_id"]
    results: list[dict[str, Any]] = []
    for turn in recording["turns"]:
        if is_action(turn):
            do_action(trip_id, turn)
            continue
        client = ReplayClient(turn["responses"])
        with db.session_scope() as s:
            out = service.chat(s, trip_id, turn["user"], client=client)
        failures: list[str] = []
        if grade_turns:
            with db.session_scope() as s:
                failures = checks.grade(s, trip_id, turn["user"], out, tool_results(s, trip_id),
                                        refine=bool(results))
        if client.responses:
            failures.append(f"{len(client.responses)} recorded responses were never used.")
        results.append({**out, "user": turn["user"], "failures": failures, "requests": client.requests})
    return results


def grade_file(path: Path) -> int:
    fresh_world()
    bad = 0
    print(f"\n== {path.stem}")
    for r in replay(json.loads(path.read_text())):
        print(f">> {r['user']}: {len(r['steps'])} steps, " + ("OK" if not r["failures"] else "FAILED"))
        for f in r["failures"]:
            print(f"   ✗ {f}")
        bad += len(r["failures"])
    return bad


def main(argv: list[str] | None = None) -> int:
    from . import suite

    p = argparse.ArgumentParser(prog="python -m grouppilot.copilot.recorder")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("record", "synthesize"):
        sp = sub.add_parser(name)
        sp.add_argument("trip_id")
        sp.add_argument("messages", nargs="+")
        sp.add_argument("--out", required=True)
    g = sub.add_parser("grade")
    g.add_argument("path")
    st = sub.add_parser("suite", help="record, synthesize or grade the conversations in copilot/suite.py")
    st.add_argument("action", choices=("record", "synthesize", "grade"))
    st.add_argument("names", nargs="*", help="only these conversations (default: all)")
    a = p.parse_args(argv)

    if a.cmd == "suite":
        bad = 0
        for conv in suite.by_name(a.names):
            path = RECORDINGS / f"{conv['name']}.json"
            if a.action != "grade":
                make = record if a.action == "record" else synthesize
                rec = make(conv["trip_id"], conv["turns"])
                path.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n")
            bad += grade_file(path)
        print(f"\n{'All conversations pass.' if not bad else f'{bad} failures.'}")
        return 1 if bad else 0
    if a.cmd in ("record", "synthesize"):
        rec = record(a.trip_id, a.messages) if a.cmd == "record" else synthesize(a.trip_id, a.messages)
        Path(a.out).write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n")
        print(f"Wrote {a.out}")
        a.path = a.out
    return 1 if grade_file(Path(a.path)) else 0


if __name__ == "__main__":
    sys.exit(main())
