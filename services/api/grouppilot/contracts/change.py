"""The safe write layer's contract: a proposed change, its preview, the approval token and execution steps.

Nothing writes to TBO except an executed Change, and a Change executes only with a valid ApprovalToken
bound to its exact diff, rupee total and the trip version it was built on.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

OpName = Literal[
    "hotel.prebook", "hotel.book", "hotel.cancel",
    "air.farequote", "air.hold", "air.ticket", "air.release_pnr", "air.change_request",
    "transfer.book", "transfer.cancel", "experience.book", "experience.cancel",
    "ledger.post", "notify", "group_desk.request", "trip.reschedule", "trip.update",
]
ChangeKind = Literal["book_quote", "add_traveller", "remove_traveller", "modify", "disruption_rebook", "refund",
                     "move_trip", "cancel_trip", "add_experience"]
ChangeStatus = Literal["proposed", "approved", "executing", "done", "voided", "failed", "rolled_back"]
Proposer = Literal["copilot", "agent", "bot", "system"]


class Op(BaseModel):
    seq: int
    op: OpName
    params: dict[str, Any] = Field(default_factory=dict)
    reversible: bool = Field(description="Can be undone without a charge (refundable hold, cancel-free booking)")
    compensation: OpName | None = Field(default=None, description="The op that undoes this one on rollback")
    expected_paise: int = 0


class MoneyLine(BaseModel):
    payer_id: str
    traveller_id: str | None = None
    kind: Literal["charge", "refund", "penalty", "fare_difference", "topup"]
    amount_paise: int
    description: str


class Deadline(BaseModel):
    what: str
    at: datetime


class ChangeDiff(BaseModel):
    """What the agent sees and approves. Hashing this (canonical JSON) is what the token binds to."""

    change_id: str
    trip_id: str
    base_version: int
    kind: ChangeKind
    summary: str
    before: list[str] = Field(default_factory=list)
    after: list[str] = Field(default_factory=list)
    ops: list[Op]
    money: list[MoneyLine]
    total_charge_paise: int
    total_refund_paise: int
    deadlines: list[Deadline] = Field(default_factory=list)
    proposed_by: Proposer = "copilot"
    expires_at: datetime


class Check(BaseModel):
    name: str
    ok: bool
    detail: str


class Preview(BaseModel):
    diff: ChangeDiff
    checks: list[Check]
    policy: list[Check]
    can_approve: bool


class ApprovalToken(BaseModel):
    """token = "v1." + base64url(payload JSON) + "." + base64url(HMAC-SHA256(secret, payload))."""

    token: str
    change_id: str
    diff_sha256: str
    total_charge_paise: int
    trip_version: int
    expires_at: datetime


class ExecutionStep(BaseModel):
    change_id: str
    seq: int
    op: OpName
    idempotency_key: str = Field(description="sha256(change_id:seq:op). The same step never runs twice.")
    status: Literal["pending", "running", "done", "failed", "compensated", "skipped"]
    attempts: int = 0
    result: dict[str, Any] = Field(default_factory=dict)
