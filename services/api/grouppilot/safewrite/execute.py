"""Execute an approved change. BUILDER 1 OWNS THIS FILE.

The contract (see docs/workstreams/builder-1-safe-write.md):
- verify the token (token.verify) and the kill switch before anything runs;
- create one ExecutionStep per op with idempotency_key = sha256(change_id:seq:op); a step already done is skipped;
- run ops in seq order through the TBO adapter; re-price on hotel.prebook and air.farequote and void the
  approval (status "voided") if the price moved, so the agent re-approves;
- on a timeout from Book or Ticket, call GetBookingDetails / BookingDetail before any retry (TBO has no
  idempotency keys), at most policy execution.max_attempts;
- if a step fails, run the compensation op of every done reversible step in reverse order (status
  "rolled_back"), then post ledger lines only for what really happened;
- bump the trip version when the change is done.
"""

from __future__ import annotations

import hashlib

from sqlalchemy.orm import Session

from ..core import audit
from ..core.policy import get_policy
from . import token as tokens
from .preview import load_diff


class ExecutionBlocked(RuntimeError):
    pass


def idempotency_key(change_id: str, seq: int, op: str) -> str:
    return hashlib.sha256(f"{change_id}:{seq}:{op}".encode()).hexdigest()


def execute(s: Session, change_id: str, token: str, actor: str = "agent") -> dict:
    row, diff = load_diff(s, change_id)
    if get_policy().kill_switch:
        raise ExecutionBlocked("Kill switch is on: nothing executes")
    if row.status != "approved":
        raise ExecutionBlocked(f"Change is {row.status}, not approved")
    from ..core import models as m

    trip = s.get(m.Trip, diff.trip_id)
    assert trip is not None
    try:
        tokens.verify(token, diff, trip.version)
    except tokens.TokenError as e:
        audit.record(s, actor, "change.token_rejected", trip_id=diff.trip_id, change_id=change_id, reason=str(e))
        s.commit()  # keep the rejection in the audit log even though the request fails
        raise ExecutionBlocked(str(e)) from e
    raise NotImplementedError("Safe execution is builder 1's first task (11-13 Dec).")
