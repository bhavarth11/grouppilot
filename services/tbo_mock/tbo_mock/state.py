"""In-memory state for the mock TBO server: demo clock, sessions, search traces, bookings, change requests,
seat and room inventory, and failure switches.

Builder 1 owns this file.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

# The demo starts a few weeks before the seeded trips.
DEFAULT_NOW = datetime(2026, 12, 20, 10, 0, 0)
TRACE_TTL = timedelta(minutes=15)

# Every write endpoint accepts these switch modes. "error" is applied before anything happens.
WRITE_MODES = ("timeout_after_commit", "price_move", "sold_out")


@dataclass
class Trace:
    trace_id: str
    created_at: datetime
    results: dict[str, dict[str, Any]] = field(default_factory=dict)  # ResultIndex -> result


@dataclass
class FailSwitch:
    """Makes the next matching call fail in a chosen way.

    modes: "error" (HTTP 500 before anything happens), "timeout_after_commit" (the call succeeds inside TBO
    but the caller gets HTTP 504 instead of the answer), "price_move" (the price changed: FareQuote/PreBook
    return the new price, Book/Ticket refuse with IsPriceChanged), "sold_out" (nothing left to sell).
    Flight cancellations are set through /sim/cancel-flight instead.
    """

    endpoint: str
    mode: str
    times: int = 1
    amount: int = 0  # for price_move, the change in INR


class MockState:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.now: datetime = DEFAULT_NOW
            self.tokens: dict[str, datetime] = {}
            self.traces: dict[str, Trace] = {}
            self.fail_switches: list[FailSwitch] = []
            self.price_moves: dict[str, int] = {}  # booking code or flight key -> INR delta
            self.cancelled_flights: set[str] = set()  # "6E2134@2027-01-14"
            self.bookings: dict[str, dict[str, Any]] = {}  # air, by str(BookingId)
            self.hotel_bookings: dict[str, dict[str, Any]] = {}  # by ConfirmationNumber
            self.transfer_bookings: dict[str, dict[str, Any]] = {}  # by BookingId
            self.experience_bookings: dict[str, dict[str, Any]] = {}  # by BookingId
            self.change_requests: dict[str, dict[str, Any]] = {}  # by str(ChangeRequestId)
            self.seats_sold: dict[str, int] = {}  # flight key -> seats held or ticketed
            self.rooms_sold: dict[str, int] = {}  # "hotel!room!night" -> rooms booked
            self.calls: list[dict[str, Any]] = []
            self._seq: dict[str, int] = {}

    # ids -------------------------------------------------------------------
    def next_id(self, kind: str, start: int) -> int:
        """Deterministic ids so every demo take shows the same booking numbers."""
        with self._lock:
            n = self._seq.get(kind, start - 1) + 1
            self._seq[kind] = n
            return n

    @staticmethod
    def code(seed: str, length: int = 6) -> str:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        h = int(hashlib.sha256(seed.encode()).hexdigest(), 16)
        out = []
        for _ in range(length):
            h, r = divmod(h, len(alphabet))
            out.append(alphabet[r])
        return "".join(out)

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
