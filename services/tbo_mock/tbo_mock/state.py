"""In-memory state for the mock TBO server: demo clock, sessions, search traces and failure switches.

Builder 1 owns this file. The read side (tokens, traces, clock) is in place; bookings,
change requests and the failure switches' effects on write calls are still to build.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

# The demo starts a few weeks before the seeded trips.
DEFAULT_NOW = datetime(2026, 12, 20, 10, 0, 0)
TRACE_TTL = timedelta(minutes=15)


@dataclass
class Trace:
    trace_id: str
    created_at: datetime
    results: dict[str, dict[str, Any]] = field(default_factory=dict)  # ResultIndex -> result


@dataclass
class FailSwitch:
    """Makes the next matching call fail in a chosen way.

    modes: "timeout_after_commit" (the call succeeds inside TBO but the response never arrives),
    "error" (HTTP 500 before anything happens), "price_move" (PreBook/FareQuote returns a new price),
    "sold_out" (Book fails, nothing left), "cancel_flight" is set through /sim/cancel-flight instead.
    """

    endpoint: str
    mode: str
    times: int = 1
    amount: int = 0  # for price_move, the change in INR


class MockState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with getattr(self, "_lock", threading.Lock()):
            self.now: datetime = DEFAULT_NOW
            self.tokens: dict[str, datetime] = {}
            self.traces: dict[str, Trace] = {}
            self.fail_switches: list[FailSwitch] = []
            self.price_moves: dict[str, int] = {}  # booking code or result index -> INR delta
            self.cancelled_flights: set[str] = set()  # "6E2134@2027-01-14"
            self.bookings: dict[str, dict[str, Any]] = {}
            self.change_requests: dict[str, dict[str, Any]] = {}
            self.calls: list[dict[str, Any]] = []

    # clock -----------------------------------------------------------------
    def advance(self, minutes: int) -> datetime:
        self.now = self.now + timedelta(minutes=minutes)
        return self.now

    # auth ------------------------------------------------------------------
    def new_token(self) -> str:
        token = str(uuid.uuid4())
        # TBO tokens stay valid until 23:59 on the day they were issued.
        self.tokens[token] = self.now.replace(hour=23, minute=59, second=59)
        return token

    def token_valid(self, token: str | None) -> bool:
        if not token:
            return False
        expiry = self.tokens.get(token)
        return expiry is not None and self.now <= expiry

    # search traces ---------------------------------------------------------
    def new_trace(self) -> Trace:
        trace = Trace(trace_id=str(uuid.uuid4()), created_at=self.now)
        self.traces[trace.trace_id] = trace
        return trace

    def get_trace(self, trace_id: str) -> Trace | None:
        trace = self.traces.get(trace_id)
        if trace is None or self.now - trace.created_at > TRACE_TTL:
            return None
        return trace

    # failure switches ------------------------------------------------------
    def take_switch(self, endpoint: str, modes: tuple[str, ...] | None = None) -> FailSwitch | None:
        """Consume one use of the first switch set for this endpoint (optionally only of the given modes)."""
        with self._lock:
            for sw in self.fail_switches:
                if sw.endpoint == endpoint and sw.times > 0 and (modes is None or sw.mode in modes):
                    sw.times -= 1
                    if sw.times == 0:
                        self.fail_switches.remove(sw)
                    return sw
        return None

    def log_call(self, endpoint: str, request: dict[str, Any]) -> None:
        self.calls.append({"at": self.now.isoformat(), "endpoint": endpoint, "request": request})


STATE = MockState()
