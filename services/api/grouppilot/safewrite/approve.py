"""Approve a previewed change: issue a token bound to its exact diff, total and trip version."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..contracts.change import ApprovalToken
from ..core import audit
from ..core import models as m
from ..core.policy import get_policy
from . import token as tokens
from .preview import preview


class NotApprovable(ValueError):
    pass


def approve(s: Session, change_id: str, approver: str) -> ApprovalToken:
    pv = preview(s, change_id)
    if not pv.can_approve:
        failed = [c.detail for c in pv.checks + pv.policy if not c.ok]
        raise NotApprovable("; ".join(failed))
    trip = s.get(m.Trip, pv.diff.trip_id)
    assert trip is not None
    tok = tokens.issue(pv.diff, trip.version, get_policy().token_ttl_minutes, approver)
    row = s.get(m.Change, change_id)
    assert row is not None
    row.status = "approved"
    audit.record(s, approver, "change.approved", trip_id=pv.diff.trip_id, change_id=change_id,
                 total_paise=pv.diff.total_charge_paise, diff_sha256=tok.diff_sha256)
    s.flush()
    return tok
