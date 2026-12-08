"""Run GroupPilot's MCP server over stdio: python -m grouppilot.mcp"""

from __future__ import annotations

import anyio
from mcp.server.stdio import stdio_server

from ..core.db import init_db
from .server import build_server


async def main() -> None:
    init_db()
    server = build_server()
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
