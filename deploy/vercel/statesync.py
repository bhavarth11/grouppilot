"""Keeps one demo's state together across Vercel function instances.

Each instance holds the whole demo in memory: the TBO mock's state and a SQLite file in /tmp. Vercel may answer
one visitor's requests from several instances, so without this the plan made on one instance is missing on the
next. The browser (web/lib/demoState.ts) carries the version of the state it last saw:

- ``x-gp-state``: the version the request expects. ``base`` is the freshly seeded demo.
- ``x-gp-next``: on a write, the version the write creates. The instance saves a snapshot under that name to a
  private Vercel Blob store before it sends the last byte of the response.

An instance that is behind, or holding another visitor's demo, waits for its in-flight requests to finish, loads
the snapshot, and then answers. Requests at the version it already holds run concurrently, so the live
execution view can poll while a booking runs.

With no Blob credentials (local runs, tests) every request passes straight through.
"""

from __future__ import annotations

import asyncio
import logging
import os
import pickle
import sqlite3
import time
import zlib
from pathlib import Path
from typing import Any

import anyio

log = logging.getLogger("grouppilot.statesync")

BASE = "base"
PREFIX = "demo-state/"
WAIT_FOR_SNAPSHOT_S = 6.0


def enabled() -> bool:
    return bool(os.environ.get("BLOB_READ_WRITE_TOKEN") or os.environ.get("BLOB_STORE_ID"))


def _parse(v: str | None) -> tuple[str | None, int]:
    if not v or v == BASE:
        return None, 0
    session, _, n = v.rpartition(".")
    try:
        return session, int(n)
    except ValueError:
        return None, 0


class Hooks:
    """How to capture and restore this process's demo state. Supplied by main.py."""

    def __init__(self, db_path: Path, reset_to_seed, capture_extra, restore_extra) -> None:
        self.db_path = db_path
        self.reset_to_seed = reset_to_seed  # () -> None
        self.capture_extra = capture_extra  # () -> dict
        self.restore_extra = restore_extra  # (dict) -> None


class StateSync:
    def __init__(self, hooks: Hooks) -> None:
        self.hooks = hooks
        self.current = BASE
        self.active = 0
        self.cond = asyncio.Condition()

    # --- snapshots -----------------------------------------------------------------------------------

    def _capture(self) -> bytes:
        # SQLite's backup API gives a consistent copy even while other requests read the database.
        src = sqlite3.connect(self.hooks.db_path)
        mem = sqlite3.connect(":memory:")
        try:
            src.backup(mem)
            db = mem.serialize()
        finally:
            src.close()
            mem.close()
        return zlib.compress(pickle.dumps({"db": db, "extra": self.hooks.capture_extra()}), 6)

    def _restore(self, blob: bytes) -> None:
        from grouppilot.core.db import reset_engine

        data = pickle.loads(zlib.decompress(blob))
        reset_engine()
        self.hooks.db_path.write_bytes(data["db"])
        self.hooks.restore_extra(data["extra"])

    def _save(self, version: str) -> None:
        from vercel.blob import sync as blob

        body = self._capture()
        t = time.perf_counter()
        blob.put_blob(f"{PREFIX}{version}.bin", body, access="private", allow_overwrite=True,
                      content_type="application/octet-stream")
        log.info("saved %s (%d KB) in %.0f ms", version, len(body) // 1024, (time.perf_counter() - t) * 1000)

    def _load(self, version: str) -> bool:
        from vercel.blob import sync as blob

        if version == BASE:
            self.hooks.reset_to_seed()
            return True
        deadline = time.monotonic() + WAIT_FOR_SNAPSHOT_S
        while True:
            try:
                got = blob.get_blob(f"{PREFIX}{version}.bin", access="private")
            except blob.BlobNotFoundError:
                if time.monotonic() > deadline:
                    return False
                time.sleep(0.3)  # the instance that made it may still be uploading
                continue
            self._restore(got.body)
            return True

    # --- request gate --------------------------------------------------------------------------------

    def _behind(self, want: str) -> bool:
        """Does this instance need to load `want` before answering?"""
        if want == self.current:
            return False
        ws, wn = _parse(want)
        cs, cn = _parse(self.current)
        # Same visitor, and this instance already holds a newer state: answer from that.
        return not (ws is not None and ws == cs and wn < cn)

    async def enter(self, want: str | None) -> bool:
        """Wait until this instance holds the state the request expects. False if that state was lost."""
        lost = False
        async with self.cond:
            while want is not None and not lost and self._behind(want):
                if self.active:
                    await self.cond.wait()
                    continue
                ok = await anyio.to_thread.run_sync(self._load, want)
                if ok:
                    self.current = want
                else:
                    lost = True
            self.active += 1
        return lost

    async def leave(self) -> None:
        async with self.cond:
            self.active -= 1
            self.cond.notify_all()

    async def wrap(self, app, scope, receive, send) -> None:
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        want = headers.get("x-gp-state")
        nxt = headers.get("x-gp-next")
        path = scope.get("path", "")
        lost = await self.enter(want)
        try:

            async def tagged(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start":
                    extra = [(b"x-gp-state", self.current.encode())]
                    if lost:
                        extra.append((b"x-gp-lost", b"1"))
                    message = {**message, "headers": [*message.get("headers", []), *extra]}
                elif message["type"] == "http.response.body" and not message.get("more_body", False):
                    if path.endswith("/demo/reset"):
                        self.current = BASE
                    elif nxt:
                        try:
                            await anyio.to_thread.run_sync(self._save, nxt)
                        except Exception:  # a failed save must not fail the request; the next instance re-seeds
                            log.exception("could not save %s", nxt)
                        self.current = nxt
                await send(message)

            await app(scope, receive, tagged)
        finally:
            await self.leave()
