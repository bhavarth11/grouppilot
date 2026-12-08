"""Append-only audit log: every tool call, proposal, approval and supplier write lands here."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .models import AuditEntry


def record(s: Session, actor: str, action: str, trip_id: str | None = None, change_id: str | None = None,
           **detail: Any) -> None:
    s.add(AuditEntry(actor=actor, action=action, trip_id=trip_id, change_id=change_id, detail=detail))
