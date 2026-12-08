"""The MCP server: it serves only read and propose tools, proposals come back with an approval link, and
nothing an MCP client does can book."""

from __future__ import annotations

import anyio
from mcp import Client

from grouppilot.core import db
from grouppilot.core import models as m
from grouppilot.mcp.server import build_server
from tbo_mock.state import STATE

from .helpers import TRIP


def mcp(fn):
    async def go():
        async with Client(build_server()) as c:
            return await fn(c)
    return anyio.run(go)


def test_lists_only_read_and_propose_tools():
    tools = mcp(lambda c: c.list_tools()).tools
    names = {t.name for t in tools}
    assert {"get_trip", "search_flights", "build_quote", "propose_booking", "propose_rebooking"} <= names
    assert not any(w in n for n in names for w in ("approve", "execute", "cancel"))
    by = {t.name: t for t in tools}
    assert by["get_trip"].annotations.read_only_hint is True
    assert by["propose_booking"].annotations.read_only_hint is False
    assert "approval happens only in GroupPilot" in by["propose_booking"].description


def test_read_tool_and_unknown_tool():
    r = mcp(lambda c: c.call_tool("get_trip", {"trip_id": TRIP}))
    assert not r.is_error and r.structured_content
    bad = mcp(lambda c: c.call_tool("execute_change", {}))
    assert bad.is_error


def test_bot_proposes_but_cannot_book(api):
    api.post(f"/trips/{TRIP}/copilot", json={"text": "Plan this from the brief"})
    quote_id = api.get(f"/trips/{TRIP}/quote").json()["id"]
    r = mcp(lambda c: c.call_tool("propose_booking", {"quote_id": quote_id}))
    assert not r.is_error, r
    data = r.structured_content
    cid = data["change_id"]
    assert data["approve_in_grouppilot"].endswith(f"/trips/{TRIP}?change={cid}")
    assert "approve in GroupPilot" in r.content[0].text
    with db.session_scope() as s:
        change = s.get(m.Change, cid)
        assert change.status == "proposed" and change.proposed_by == "bot"
        actors = {a.actor for a in s.query(m.AuditEntry).filter_by(action="tool.propose_booking")}
    assert "bot" in actors
    assert not STATE.bookings and not STATE.hotel_bookings and not STATE.transfer_bookings


def test_propose_error_is_reported():
    r = mcp(lambda c: c.call_tool("propose_rebooking", {"trip_id": TRIP}))
    assert r.is_error and "No flight" in r.content[0].text
