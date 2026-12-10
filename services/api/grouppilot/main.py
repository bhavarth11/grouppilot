"""GroupPilot API."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .copilot.routes import router as copilot_router
from .core.db import init_db
from .ops.demo import router as demo_router
from .ops.routes import router as ops_router
from .ops.views import router as views_router
from .safewrite.routes import router as changes_router
from .tools import registry
from .trips.routes import router as trips_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    registry.load_all()
    yield


app = FastAPI(title="GroupPilot API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[get_settings().web_base_url], allow_methods=["*"],
                   allow_headers=["*"], expose_headers=["x-gp-state", "x-gp-lost"])
for r in (trips_router, copilot_router, changes_router, ops_router, demo_router, views_router):
    app.include_router(r)


@app.get("/health")
def health() -> dict[str, str]:
    from .copilot.service import mode

    st = get_settings()
    return {"status": "ok", "tbo_mode": st.tbo_mode, "copilot": mode()}


@app.get("/tools")
def list_tools() -> list[dict]:
    """The one tool layer, as the copilot and MCP see it."""
    registry.load_all()
    return [{"name": t.name, "kind": t.kind, "description": t.description} for t in
            sorted(registry.REGISTRY.values(), key=lambda t: t.name)]
