"""The Vercel state gate (deploy/vercel/statesync.py): one visitor's demo follows them across instances, and two
visitors never see each other's state, even when they start at the same moment on the same instance."""

from __future__ import annotations

import asyncio
import importlib.util
import sqlite3
import sys
import types
from pathlib import Path

import httpx
import pytest
from fastapi import Depends, FastAPI

ROOT = Path(__file__).resolve().parents[3]


def _load_statesync():
    spec = importlib.util.spec_from_file_location("gp_statesync", ROOT / "deploy" / "vercel" / "statesync.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ss = _load_statesync()


@pytest.fixture
def blobs(monkeypatch):
    """A stand-in for vercel.blob.sync: a dict shared by every instance."""
    store: dict[str, bytes] = {}

    class BlobNotFoundError(Exception):
        pass

    def put_blob(path, body, **_):
        store[path] = bytes(body)

    def get_blob(path, **_):
        if path not in store:
            raise BlobNotFoundError(path)
        return types.SimpleNamespace(body=store[path])

    sync = types.ModuleType("vercel.blob.sync")
    sync.put_blob, sync.get_blob, sync.BlobNotFoundError = put_blob, get_blob, BlobNotFoundError
    blob = types.ModuleType("vercel.blob")
    blob.sync = sync
    vercel = types.ModuleType("vercel")
    vercel.blob = blob
    monkeypatch.setitem(sys.modules, "vercel", vercel)
    monkeypatch.setitem(sys.modules, "vercel.blob", blob)
    monkeypatch.setitem(sys.modules, "vercel.blob.sync", sync)
    monkeypatch.setattr(ss, "WAIT_FOR_SNAPSHOT_S", 0.2)
    # Restoring swaps the database file; the shared engine isn't involved here.
    monkeypatch.setattr("grouppilot.core.db.reset_engine", lambda *a, **k: None)
    return store


class Instance:
    """One function instance: its own in-memory demo (a list of items) behind its own gate."""

    def __init__(self, tmp: Path, name: str) -> None:
        db = tmp / f"{name}.db"
        sqlite3.connect(db).close()
        self.items: list[str] = []
        self.seeds = 0
        self.release = asyncio.Event()
        self.gate = ss.StateSync(ss.Hooks(db, self._seed, lambda: {"items": list(self.items)}, self._restore))
        api = FastAPI()

        @api.get("/items")
        async def items() -> dict:
            return {"items": list(self.items)}

        @api.post("/add/{item}")
        async def add(item: str, slow: bool = False) -> dict:
            self.items.append(item)
            if slow:
                await self.release.wait()
            return {"ok": True}

        async def session():
            """Like grouppilot.core.db.get_session: the write is committed when the request's session closes."""
            pending: list[str] = []
            yield pending
            self.items += pending

        @api.post("/commit/{item}")
        async def commit(item: str, pending: list = Depends(session)) -> dict:
            pending.append(item)
            return {"ok": True}

        @api.post("/boom")
        async def boom() -> dict:
            raise RuntimeError("boom")

        @api.post("/demo/reset")
        async def reset() -> dict:
            self._seed()
            return {"ok": True}

        async def asgi(scope, receive, send):
            await self.gate.wrap(api, scope, receive, send)

        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=asgi), base_url="http://i")

    def _seed(self) -> None:
        self.items = []
        self.seeds += 1

    def _restore(self, extra: dict) -> None:
        self.items = list(extra["items"])


class Visitor:
    """What web/lib/demoState.ts does: its own lineage, the version it last saw, the version a write makes."""

    def __init__(self, session: str) -> None:
        self.session, self.n = session, 0

    async def get(self, inst: Instance) -> httpx.Response:
        return await inst.client.get("/items", headers={"x-gp-state": f"{self.session}.{self.n}"})

    async def add(self, inst: Instance, item: str, **params) -> httpx.Response:
        h = {"x-gp-state": f"{self.session}.{self.n}", "x-gp-next": f"{self.session}.{self.n + 1}"}
        r = await inst.client.post(f"/add/{item}", headers=h, params=params)
        self.n += 1
        return r


    async def post(self, inst: Instance, path: str) -> httpx.Response:
        h = {"x-gp-state": f"{self.session}.{self.n}", "x-gp-next": f"{self.session}.{self.n + 1}"}
        r = await inst.client.post(path, headers=h)
        self.n += 1
        return r


def run(coro):
    return asyncio.run(coro)


def test_a_visitors_demo_follows_them_to_another_instance(tmp_path, blobs):
    async def go():
        a, b = Instance(tmp_path, "a"), Instance(tmp_path, "b")
        x = Visitor("x")
        await x.add(a, "plan")
        await x.add(b, "book")  # b loads x.1, adds, saves x.2
        assert (await x.get(a)).json()["items"] == ["plan", "book"]
        assert a.seeds == 0  # a claimed its untouched seed for x without re-seeding

    run(go())


def test_two_visitors_starting_together_never_share_state(tmp_path, blobs):
    async def go():
        a = Instance(tmp_path, "a")
        x, y = Visitor("x"), Visitor("y")
        slow = asyncio.create_task(x.add(a, "x-plan", slow=True))
        await asyncio.sleep(0.05)
        other = asyncio.create_task(y.add(a, "y-plan"))
        await asyncio.sleep(0.05)
        assert not other.done()  # y waits for x's write to finish instead of joining it
        a.release.set()
        await slow
        await other
        assert (await y.get(a)).json()["items"] == ["y-plan"]
        assert (await x.get(a)).json()["items"] == ["x-plan"]

    run(go())


def test_a_read_sent_before_the_last_write_returned_is_answered_from_the_newer_state(tmp_path, blobs):
    async def go():
        a = Instance(tmp_path, "a")
        x = Visitor("x")
        await x.add(a, "plan")
        await x.add(a, "book")
        r = await a.client.get("/items", headers={"x-gp-state": "x.1"})
        assert r.json()["items"] == ["plan", "book"]  # not rolled back to x.1

    run(go())


def test_after_a_reset_a_new_lineage_starts_clean_everywhere(tmp_path, blobs):
    async def go():
        a, b = Instance(tmp_path, "a"), Instance(tmp_path, "b")
        x = Visitor("x")
        await x.add(a, "plan")
        await x.add(b, "book")
        assert (await a.client.post("/demo/reset")).headers["x-gp-state"] == ss.DIRTY
        z = Visitor("z")  # the browser starts a new session after a reset
        assert (await z.get(a)).json()["items"] == []
        assert (await z.get(b)).json()["items"] == []  # b still held x's booking: it re-seeds

    run(go())


def test_a_write_that_names_no_version_leaves_the_instance_dirty(tmp_path, blobs):
    async def go():
        a = Instance(tmp_path, "a")
        x = Visitor("x")
        await x.add(a, "plan")
        await a.client.post("/add/stray")  # e.g. a script without the headers
        assert a.gate.current == ss.DIRTY
        assert (await x.get(a)).json()["items"] == ["plan"]  # reloaded x.1, without the stray write

    run(go())


def test_a_lost_snapshot_reseeds_instead_of_answering_from_someone_elses_demo(tmp_path, blobs):
    async def go():
        a = Instance(tmp_path, "a")
        y = Visitor("y")
        await y.add(a, "y-plan")
        x = Visitor("x")
        x.n = 5  # a version that was never saved
        r = await x.get(a)
        assert r.headers.get("x-gp-lost") == "1"
        assert r.json()["items"] == []

    run(go())


def test_a_write_committed_when_its_session_closes_is_in_the_snapshot(tmp_path, blobs):
    """An approval commits after the response is produced. The next request, on another instance, must see it."""
    async def go():
        a, b = Instance(tmp_path, "a"), Instance(tmp_path, "b")
        x = Visitor("x")
        await x.post(a, "/commit/approval")
        assert (await x.get(b)).json()["items"] == ["approval"]
        assert (await x.get(a)).json()["items"] == ["approval"]

    run(go())


def test_an_error_page_still_reaches_the_browser_and_saves_nothing(tmp_path, blobs):
    async def go():
        a = Instance(tmp_path, "a")
        a.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=a.client._transport.app,
                                                                   raise_app_exceptions=False), base_url="http://i")
        r = await Visitor("x").post(a, "/boom")
        assert r.status_code == 500 and r.text
        assert not blobs and a.gate.current == ss.DIRTY

    run(go())
