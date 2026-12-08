"""GroupPilot as an MCP server, for outside bots and assistants.

It serves the same tools the copilot uses (`tools.registry.REGISTRY`), and only the "read" and "propose" ones.
Nothing here can approve or execute: a propose tool returns the change id and a link to the trip page, where an
agent previews the exact diff and rupee total and approves it. Every call is audited with actor "bot".
"""

from __future__ import annotations

import json
from typing import Any

import mcp_types as types
from mcp.server.lowlevel import Server

from ..config import get_settings
from ..core import db
from ..core import models as m
from ..tools import registry

SERVED_KINDS = ("read", "propose")
INSTRUCTIONS = (
    "GroupPilot plans group trips on TBO: search flights, hotels and transfers, build a quote split by who pays, "
    "and propose bookings. Proposals are never booked by this server: each returns a change_id and a link where "
    "a travel agent reviews and approves it in GroupPilot. Prices come only from TBO search results."
)


def served_tools() -> list[registry.Tool]:
    registry.load_all()
    return sorted((t for t in registry.REGISTRY.values() if t.kind in SERVED_KINDS), key=lambda t: t.name)


def _tool_def(t: registry.Tool) -> types.Tool:
    read = t.kind == "read"
    return types.Tool(
        name=t.name,
        description=t.description + ("" if read else " Returns a link: approval happens only in GroupPilot."),
        input_schema=t.schema(),
        annotations=types.ToolAnnotations(read_only_hint=read, destructive_hint=False, idempotent_hint=read,
                                          open_world_hint=True),
    )


def approval_link(trip_id: str, change_id: str) -> str:
    return f"{get_settings().web_base_url.rstrip('/')}/trips/{trip_id}?change={change_id}"


def call(name: str, arguments: dict[str, Any] | None) -> tuple[dict[str, Any], str, bool]:
    """Run one tool as the "bot" actor. Returns (data, text, ok)."""
    tool = next((t for t in served_tools() if t.name == name), None)
    if tool is None:
        return {"error": f"Unknown tool {name}"}, f"Unknown tool {name}", False
    args = dict(arguments or {})
    with db.session_scope() as s:
        ctx = registry.ToolContext(session=s, actor="bot", trip_id=args.get("trip_id"))
        r = registry.call(ctx, name, args)
        data = dict(r.data)
        if r.ok and tool.kind == "propose" and data.get("change_id"):
            change = s.get(m.Change, data["change_id"])
            trip_id = change.trip_id if change else args.get("trip_id", "")
            data["approve_in_grouppilot"] = approval_link(trip_id, data["change_id"])
            data["status"] = "proposed: an agent must approve it in GroupPilot; this server cannot book"
    text = r.summary
    if "approve_in_grouppilot" in data:
        text += f"\nReview and approve in GroupPilot: {data['approve_in_grouppilot']}"
    return data, text, r.ok


async def _list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
    return types.ListToolsResult(tools=[_tool_def(t) for t in served_tools()])


async def _call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
    data, text, ok = call(params.name, params.arguments)
    body = text + "\n\n" + json.dumps(data, default=str, ensure_ascii=False)
    return types.CallToolResult(content=[types.TextContent(type="text", text=body)],
                                structured_content=json.loads(json.dumps(data, default=str)), is_error=not ok)


def build_server() -> Server[Any]:
    return Server("grouppilot", version="0.1.0", instructions=INSTRUCTIONS,
                  on_list_tools=_list_tools, on_call_tool=_call_tool)
