"""Operations: audit log, AI cost meter, kill switch, policy."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core import audit, cost
from ..core import models as m
from ..core.db import get_session
from ..core.policy import get_policy

router = APIRouter(prefix="/ops", tags=["ops"])


@router.get("/audit")
def get_audit(trip_id: str | None = None, limit: int = 200, s: Session = Depends(get_session)) -> list[dict[str, Any]]:
    q = s.query(m.AuditEntry)
    if trip_id:
        q = q.filter_by(trip_id=trip_id)
    return [{"at": a.at, "actor": a.actor, "action": a.action, "trip_id": a.trip_id, "change_id": a.change_id,
             "detail": a.detail} for a in q.order_by(m.AuditEntry.id.desc()).limit(limit)]


@router.get("/cost/{trip_id}")
def get_cost(trip_id: str, s: Session = Depends(get_session)) -> dict[str, Any]:
    return cost.trip_cost(s, trip_id)


class KillSwitchIn(BaseModel):
    enabled: bool
    by: str = "agent"


@router.get("/policy")
def get_policy_doc() -> dict[str, Any]:
    return get_policy().raw


@router.post("/kill-switch")
def set_kill_switch(body: KillSwitchIn, s: Session = Depends(get_session)) -> dict[str, Any]:
    """Flips the switch in memory for this process (the demo control). The policy file stays the default."""
    pol = get_policy()
    pol.raw.setdefault("kill_switch", {})["enabled"] = body.enabled
    audit.record(s, body.by, "ops.kill_switch", enabled=body.enabled)
    return {"enabled": pol.kill_switch}
