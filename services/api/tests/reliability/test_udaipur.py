"""The wedding trip: 40 guests from Delhi and Mumbai, children and an infant, two hosting families. It must book
end to end, keep the infant on the same PNR as their adult, and send children and infants with their dates
of birth."""

from __future__ import annotations

import pytest
from safewrite.helpers import approve, no_sleep, propose, run

from grouppilot.core import db
from grouppilot.core import models as m
from tbo_mock.state import STATE

TRIP = "trp_udaipur_wedding"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    no_sleep(monkeypatch)


def test_udaipur_books_end_to_end(api):
    cid = propose(api, TRIP)
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "done", [st for st in r["steps"] if st["status"] != "done"]
    with db.session_scope() as s:
        people = {t.id: t.data for t in s.query(m.Traveller).filter_by(trip_id=TRIP)}
    by_name = {}
    for b in STATE.bookings.values():
        for p in b["Passengers"]:
            by_name.setdefault(f'{p["FirstName"]} {p["LastName"]}', []).append((b["BookingId"], p))
    for t in people.values():
        if t["pax_type"] in ("child", "infant"):
            for _, p in by_name.get(t["full_name"], []):
                assert p["DateOfBirth"] == t["date_of_birth"]
        if t["pax_type"] == "infant" and t.get("linked_adult_id"):
            adult = people[t["linked_adult_id"]]["full_name"]
            infant_pnrs = {bid for bid, _ in by_name[t["full_name"]]}
            adult_pnrs = {bid for bid, _ in by_name[adult]}
            assert infant_pnrs <= adult_pnrs, "an infant must fly on the same PNR as their adult"


def test_pnr_groups_keep_infants_with_their_adult_and_off_the_seat_count(api):
    from grouppilot.safewrite.propose import pnr_groups

    with db.session_scope() as s:
        rows = s.query(m.Traveller).filter_by(trip_id=TRIP).all()
        infant = next(t for t in rows if t.data["pax_type"] == "infant")
        adult = infant.data["linked_adult_id"]
        others = [t.id for t in rows if t.id not in (infant.id, adult) and t.data["pax_type"] != "infant"][:9]
        # the adult is the 10th seated traveller, the infant listed first: a plain split would separate them
        groups = pnr_groups(s, [infant.id, *others, adult], 9)
        seated = {t.id for t in rows if t.data["pax_type"] != "infant"}
    assert [len([x for x in g if x in seated]) for g in groups] == [9, 1]
    assert groups[1] == [adult, infant.id]
