"""Every child and infant in the seeds has a date of birth that fits their fare type on the travel date."""

from __future__ import annotations

from datetime import date

from grouppilot.core import models as m


def age_on(born: date, day: date) -> int:
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))


def test_children_and_infants_have_dates_of_birth(session):
    checked = 0
    for trip in session.query(m.Trip):
        start = date.fromisoformat(trip.data["start_date"])
        for t in session.query(m.Traveller).filter_by(trip_id=trip.id):
            kind = t.data.get("pax_type", "adult")
            if kind == "adult":
                continue
            assert t.data.get("date_of_birth"), f"{t.id} ({kind}) has no date of birth"
            age = age_on(date.fromisoformat(t.data["date_of_birth"]), start)
            assert (age < 2) if kind == "infant" else (2 <= age < 12), f"{t.id} is {age} on {start}, not a {kind}"
            checked += 1
    assert checked == 6
