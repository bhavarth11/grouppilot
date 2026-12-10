"""Load the seeded trips in seeds/ into the database. Run: python -m grouppilot.core.seed"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..config import get_settings
from ..contracts.trip import TripSeed
from . import models as m
from .db import init_db, session_scope

REPO = Path(__file__).resolve().parents[4]


def seeds_dir() -> Path:
    p = Path(get_settings().seeds_path)
    return p if p.is_absolute() else REPO / p
TRIP_TABLES = (m.CopilotStep, m.CopilotMessage, m.LineItem, m.Booking, m.ExecutionStep, m.Change, m.Quote,
               m.SearchOption, m.Traveller, m.Household, m.Payer, m.AiCall, m.AuditEntry)


def load_seed(s: Session, seed: TripSeed) -> None:
    trip_id = seed.trip.id
    for table in TRIP_TABLES:
        if table is m.ExecutionStep:
            change_ids = [c for (c,) in s.query(m.Change.id).filter(m.Change.trip_id == trip_id)]
            if change_ids:
                s.execute(delete(m.ExecutionStep).where(m.ExecutionStep.change_id.in_(change_ids)))
            continue
        s.execute(delete(table).where(table.trip_id == trip_id))
    s.execute(delete(m.Trip).where(m.Trip.id == trip_id))
    s.merge(m.Agency(id=seed.agency.id, name=seed.agency.name, city=seed.agency.city))
    s.flush()
    s.add(m.Trip(id=trip_id, agency_id=seed.agency.id, status=seed.trip.status, version=seed.trip.version,
                 data=seed.trip.model_dump(mode="json")))
    s.flush()
    for p in seed.payers:
        s.add(m.Payer(id=p.id, trip_id=trip_id, data=p.model_dump(mode="json")))
    for h in seed.households:
        s.add(m.Household(id=h.id, trip_id=trip_id, data=h.model_dump(mode="json")))
    s.flush()
    for t in seed.travellers:
        s.add(m.Traveller(id=t.id, trip_id=trip_id, household_id=t.household_id, origin=t.origin,
                          data=t.model_dump(mode="json")))


def load_all(folder: Path | None = None) -> list[str]:
    init_db()
    loaded = []
    with session_scope() as s:
        for path in sorted((folder or seeds_dir()).glob("*.json")):
            seed = TripSeed.model_validate(json.loads(path.read_text()))
            load_seed(s, seed)
            loaded.append(seed.trip.id)
    return loaded


if __name__ == "__main__":
    print("Loaded:", ", ".join(load_all()))
