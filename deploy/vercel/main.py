"""GroupPilot on Vercel: the API and the mock TBO in one Python function.

scripts/build_vercel.sh copies this file and statesync.py next to the grouppilot and tbo_mock packages, policy/
and seeds/. The mock runs in-process (the adapter talks to it through an ASGI test client), and the database is
SQLite in /tmp. Each instance starts from the seeded trips; statesync.py keeps one visitor's demo together when
Vercel spreads their requests over several instances.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DB = Path(os.environ.get("GP_DB_PATH", "/tmp/grouppilot.db"))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{DB}")
os.environ.setdefault("POLICY_PATH", str(HERE / "policy" / "policy.yaml"))
os.environ.setdefault("SEEDS_PATH", str(HERE / "seeds"))
os.environ.setdefault("TBO_MODE", "mock")

from fastapi.testclient import TestClient  # noqa: E402
from statesync import Hooks, StateSync, enabled  # noqa: E402

from grouppilot.adapters.tbo import TboClient, set_tbo  # noqa: E402
from grouppilot.core import seed  # noqa: E402
from grouppilot.core.db import reset_engine  # noqa: E402
from grouppilot.core.policy import get_policy, reload_policy  # noqa: E402
from grouppilot.main import app as api  # noqa: E402
from grouppilot.tools import registry  # noqa: E402
from tbo_mock.app import app as mock_app  # noqa: E402
from tbo_mock.state import STATE  # noqa: E402


def _connect_mock() -> None:
    # A fresh client re-authenticates, so its token is valid in whichever mock state is loaded.
    set_tbo(TboClient(http=TestClient(mock_app)))


def _reset_to_seed() -> None:
    STATE.reset()
    reset_engine()
    DB.unlink(missing_ok=True)
    reload_policy()
    seed.load_all()
    _connect_mock()


def _capture_extra() -> dict[str, Any]:
    with STATE._lock:
        mock = {k: v for k, v in vars(STATE).items() if k != "_lock"}
    return {"mock": mock, "kill_switch": get_policy().raw.get("kill_switch")}


def _restore_extra(extra: dict[str, Any]) -> None:
    with STATE._lock:
        vars(STATE).update(extra["mock"])
    pol = reload_policy()
    if extra.get("kill_switch") is not None:
        pol.raw["kill_switch"] = extra["kill_switch"]
    _connect_mock()


_connect_mock()
seed.load_all()
registry.load_all()
SYNC = StateSync(Hooks(DB, _reset_to_seed, _capture_extra, _restore_extra)) if enabled() else None


async def app(scope, receive, send):
    """Serve the API under /api as well as at the root, whichever path the platform forwards."""
    if scope["type"] in ("http", "websocket"):
        path = scope.get("path", "")
        if path == "/api" or path.startswith("/api/"):
            scope = {**scope, "path": path[4:] or "/", "raw_path": (path[4:] or "/").encode()}
    if SYNC is not None and scope["type"] == "http":
        await SYNC.wrap(api, scope, receive, send)
    else:
        await api(scope, receive, send)
