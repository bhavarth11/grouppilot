"""Keeps one demo's state together across Vercel function instances.

Each instance holds the whole demo in memory: the TBO mock's state and a SQLite file in /tmp. Vercel may answer
one visitor's requests from several instances, so without this the plan made on one instance is missing on the
next. The browser (web/lib/demoState.ts) gives each visitor their own lineage of versions, ``<session>.<n>``,
and carries the version it last saw:

- ``x-gp-state``: the version the request expects. ``<session>.0`` is the freshly seeded demo.
- ``x-gp-next``: on a write, the version the write creates. The instance saves a snapshot under that name to a
  private Vercel Blob store after the write is committed and before it sends the last byte of the response.

An instance holding any other state (another visitor's demo, an older version, or state nobody can name) waits
for its in-flight requests to finish, loads the snapshot (or re-seeds for ``.0``), and then answers. Requests at
the version it already holds run concurrently, so the live execution view can poll while a booking runs.

Rules that keep visitors apart:

- Only one visitor's lineage is ever live on an instance, so two visitors never share in-memory state, not even
  the seeded start.
- A write that names no version, a reset in progress, a write that lost its snapshot, or a write whose response
  never finished leaves the instance "dirty": the next request re-loads before it answers.
- If a snapshot cannot be found, the instance re-seeds rather than answer from someone else's state, and tells
  the browser (``x-gp-lost``) to start a new lineage.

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

BASE = "base"  # freshly seeded and untouched: any visitor's ``.0`` can adopt it without re-seeding
DIRTY = "dirty"  # state that matches no version
PREFIX = "demo-state/"
WAIT_FOR_SNAPSHOT_S = 6.0
READS = frozenset({"GET", "HEAD", "OPTIONS"})


def enabled() -> bool:
    return bool(os.environ.get("BLOB_READ_WRITE_TOKEN") or os.environ.get("BLOB_STORE_ID"))


def _parse(v: str | None) -> tuple[str | None, int]:
    """``"abc.3"`` -> ``("abc", 3)``. BASE, DIRTY and anything malformed -> ``(None, 0)``."""
    if not v or v in (BASE, DIRTY):
        return None, 0
    session, _, n = v.rpartition(".")
    try:
        return (session or None), int(n)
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

        if _parse(version)[1] == 0:  # a visitor's start (or the old shared "base")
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
        # Same visitor, and this instance already holds a newer state (a read sent before their last write
        # returned): answer from the newer one rather than roll their write back.
        return not (ws is not None and ws == cs and wn < cn)

    async def enter(self, want: str | None, *, write: bool, reset: bool) -> bool:
        """Wait until this instance holds the state the request expects. True if that state was lost."""
        async with self.cond:
            if reset:
                # A reset rewrites everything, so it waits for this instance to be idle and runs alone.
                while self.active:
                    await self.cond.wait()
                self.current = DIRTY
                self.active += 1
                return False
            if want is None:
                if write:
                    self.current = DIRTY  # an unversioned write: this state is nobody's version any more
                self.active += 1
                return False
            lost = False
            while self._behind(want):
                if self.active:
                    await self.cond.wait()
                    continue
                ws, wn = _parse(want)
                if self.current == BASE and ws is not None and wn == 0:
                    self.current = want  # untouched seed: claim it for this visitor
                    break
                if await anyio.to_thread.run_sync(self._load, want):
                    self.current = want
                    break
                # Never answer from another visitor's state: start over from the seed.
                log.warning("snapshot %s not found; re-seeding", want)
                await anyio.to_thread.run_sync(self.hooks.reset_to_seed)
                self.current = DIRTY if write else BASE
                lost = True
                break
            self.active += 1
            return lost

    async def leave(self) -> None:
        async with self.cond:
            self.active -= 1
            self.cond.notify_all()

    async def wrap(self, app, scope, receive, send) -> None:
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        method = scope.get("method", "GET").upper()
        write = method not in READS
        reset = write and scope.get("path", "").endswith("/demo/reset")
        want = None if reset else headers.get("x-gp-state")
        nxt = headers.get("x-gp-next") if write and not reset else None
        lost = await self.enter(want, write=write, reset=reset)
        finished = False
        last: dict[str, Any] | None = None
        try:

            async def tagged(message: dict[str, Any]) -> None:
                nonlocal last
                if message["type"] == "http.response.start":
                    extra = [(b"x-gp-state", self.current.encode())]
                    if lost:
                        extra.append((b"x-gp-lost", b"1"))
                    message = {**message, "headers": [*message.get("headers", []), *extra]}
                elif write and message["type"] == "http.response.body" and not message.get("more_body", False):
                    last = message  # held back until the snapshot is saved, below
                    return
                await send(message)

            try:
                await app(scope, receive, tagged)
            except Exception:
                if last is not None:  # an error page: send it, and leave the instance dirty
                    await send(last)
                raise
            # Only now is the write committed: FastAPI closes the request's database session after the response has
            # been produced. A snapshot taken any earlier would miss the write, and the visitor's next request
            # could land on another instance and load it.
            if last is not None:
                if reset:
                    self.current = BASE
                elif nxt and not lost:
                    try:
                        await anyio.to_thread.run_sync(self._save, nxt)
                        self.current = nxt
                    except Exception:  # a failed save must not fail the request; others will re-seed
                        log.exception("could not save %s", nxt)
                        self.current = DIRTY
                elif want is not None:
                    self.current = DIRTY  # a write that names no next version
                finished = True
                await send(last)
        finally:
            if write and not finished:
                self.current = DIRTY  # the response never completed, so nobody saved what the write changed
            await self.leave()
