"""Preview a proposed change: the diff plus every check and policy rule, and whether it can be approved.
Builder 1 extends the checks (live re-price via PreBook and FareQuote, seat counts, payment status)."""

from __future__ import annotations

import math
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from ..contracts.change import ChangeDiff, Check, Preview
from ..core import models as m
from ..core.policy import get_policy


def load_diff(s: Session, change_id: str) -> tuple[m.Change, ChangeDiff]:
    row = s.get(m.Change, change_id)
    if row is None:
        raise ValueError(f"No change {change_id}")
    return row, ChangeDiff.model_validate(row.diff)


def _seats(s: Session, traveller_ids: list[str]) -> int:
    """Seats a PNR takes: TBO's limit of 9 counts adults and children, not infants."""
    if not traveller_ids:
        return 0
    rows = s.query(m.Traveller).filter(m.Traveller.id.in_(traveller_ids)).all()
    return sum(1 for t in rows if t.data.get("pax_type") != "infant") + \
        (len(traveller_ids) - len(rows))


def preview(s: Session, change_id: str) -> Preview:
    row, diff = load_diff(s, change_id)
    trip = s.get(m.Trip, diff.trip_id)
    policy = get_policy()
    now = datetime.now(UTC).replace(tzinfo=None)
    # Minutes left, not a clock time: the demo runs on its own date, and the desk may be in another time zone.
    left = math.ceil((diff.expires_at - now).total_seconds() / 60)
    checks = [
        Check(name="status", ok=row.status == "proposed", detail=f"Change is {row.status}"),
        Check(name="trip_version", ok=trip is not None and trip.version == diff.base_version,
              detail="Trip unchanged since this was proposed" if trip and trip.version == diff.base_version
              else "The trip changed since this was proposed: propose again"),
        Check(name="not_expired", ok=diff.expires_at > now, detail=f"Proposal valid for {left} more minute{'' if left == 1 else 's'}" if left > 0
              else "This proposal has expired: propose again"),
    ]
    first_irreversible = next((o.seq for o in diff.ops if not o.reversible), None)
    late_reversible = [o for o in diff.ops if first_irreversible and o.seq > first_irreversible and o.reversible
                       and o.op not in ("ledger.post", "notify", "trip.reschedule", "trip.update")]
    rules = [
        Check(name="kill_switch", ok=not policy.kill_switch,
              detail="Kill switch is on: nothing executes" if policy.kill_switch else "Kill switch off"),
        Check(name="irreversible_last", ok=not late_reversible,
              detail="Steps that can't be undone run last" if not late_reversible
              else "A reversible step runs after one that can't be undone"),
        Check(name="pnr_size", ok=all(_seats(s, o.params.get("travellers", [])) <= policy.max_pax_per_pnr
                                      for o in diff.ops if o.op.startswith("air.")),
              detail=f"Every PNR has at most {policy.max_pax_per_pnr} seated travellers (infants ride on a lap)"),
    ]
    return Preview(diff=diff, checks=checks, policy=rules, can_approve=all(c.ok for c in checks + rules))
