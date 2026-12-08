"""Tool registry. Each tool has a pydantic input model (its JSON schema goes to Claude and to MCP), a kind
("read" or "propose") and a handler that returns JSON plus a one-line summary for the on-screen steps."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from ..contracts.tools import ToolKind
from ..core import audit


@dataclass
class ToolContext:
    session: Session
    actor: str = "copilot"  # copilot | agent | bot
    trip_id: str | None = None


@dataclass
class ToolResult:
    data: dict[str, Any]
    summary: str
    ok: bool = True


@dataclass
class Tool:
    name: str
    description: str
    kind: ToolKind
    input_model: type[BaseModel]
    handler: Callable[[ToolContext, Any], ToolResult]
    tags: list[str] = field(default_factory=list)

    def schema(self) -> dict[str, Any]:
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return schema


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, kind: ToolKind, input_model: type[BaseModel]):
    def wrap(fn: Callable[[ToolContext, Any], ToolResult]) -> Callable[[ToolContext, Any], ToolResult]:
        REGISTRY[name] = Tool(name, description, kind, input_model, fn)
        return fn

    return wrap


def anthropic_tools() -> list[dict[str, Any]]:
    """Tool definitions for the Messages API, in a stable order so the prompt cache holds."""
    return [{"name": t.name, "description": t.description, "input_schema": t.schema()}
            for t in sorted(REGISTRY.values(), key=lambda t: t.name)]


def call(ctx: ToolContext, name: str, args: dict[str, Any]) -> ToolResult:
    t = REGISTRY.get(name)
    if t is None:
        return ToolResult({"error": f"Unknown tool {name}"}, f"Unknown tool {name}", ok=False)
    try:
        parsed = t.input_model.model_validate(args)
    except ValidationError as e:
        return ToolResult({"error": "Invalid input", "details": e.errors(include_url=False)},
                          f"{name}: invalid input", ok=False)
    trip_id = getattr(parsed, "trip_id", None) or ctx.trip_id
    try:
        result = t.handler(ctx, parsed)
    except Exception as e:  # a tool failure goes back to the model as an error result, never crashes the loop
        result = ToolResult({"error": str(e)}, f"{name} failed: {e}", ok=False)
    audit.record(ctx.session, ctx.actor, f"tool.{name}", trip_id=trip_id, ok=result.ok, summary=result.summary)
    return result


# Builders register tools from their own folders (safewrite/tools.py, copilot/tools.py, trips/tools.py) so they
# never need to edit this package. A missing module is fine; a broken one fails loudly.
OPTIONAL_TOOL_MODULES = ("grouppilot.safewrite.tools", "grouppilot.copilot.tools", "grouppilot.trips.tools")


def load_all() -> None:
    """Import every tool module so its @tool decorators register."""
    import importlib

    from . import quote, search, trip  # noqa: F401

    for name in OPTIONAL_TOOL_MODULES:
        try:
            importlib.import_module(name)
        except ModuleNotFoundError as e:
            if e.name != name:
                raise
