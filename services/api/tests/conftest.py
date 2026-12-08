"""Every test gets a fresh database, a fresh in-process mock TBO, and both seeded trips."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from grouppilot.adapters.tbo import TboClient, set_tbo
from grouppilot.config import get_settings
from grouppilot.core import db, seed
from grouppilot.core.policy import reload_policy
from grouppilot.tools import registry
from tbo_mock.app import app as mock_app
from tbo_mock.state import STATE


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "copilot_mode", "scripted")
    monkeypatch.setattr(st, "approval_secret", "test-secret")
    import os

    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/test.db"
    db.reset_engine(url)
    if url.startswith("postgresql"):
        from grouppilot.core import models  # noqa: F401

        db.Base.metadata.drop_all(db.engine())
    seed.load_all()
    STATE.reset()
    set_tbo(TboClient(http=TestClient(mock_app)))
    reload_policy()
    registry.load_all()
    yield
    set_tbo(None)
    db.reset_engine()


@pytest.fixture
def session():
    with db.session_scope() as s:
        yield s


@pytest.fixture
def api():
    from grouppilot.main import app

    with TestClient(app) as c:
        yield c
