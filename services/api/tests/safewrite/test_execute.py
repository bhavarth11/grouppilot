"""Execution details beyond the 15 scenarios: hotel reconcile, retry after a 5xx, idempotency keys, audit."""

from __future__ import annotations

import pytest

from grouppilot.core import db
from grouppilot.core import models as m
from grouppilot.safewrite.execute import idempotency_key
from tbo_mock.state import STATE, FailSwitch

from .helpers import LCC_MINI, approve, build_change, no_sleep, run


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    no_sleep(monkeypatch)


def test_hotel_book_timeout_is_reconciled_not_rebooked(api):
    cid = build_change(**LCC_MINI)
    STATE.fail_switches.append(FailSwitch("Hotel.Book", "timeout_after_commit"))
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "done", r
    step = next(st for st in r["steps"] if st["op"] == "hotel.book")
    assert step["result"]["reconciled"] is True
    assert len(STATE.hotel_bookings) == 1


def test_server_error_before_commit_retries_once_found_missing(api):
    cid = build_change(**LCC_MINI)
    STATE.fail_switches.append(FailSwitch("Transfer.Book", "error"))
    r = run(api, cid, approve(api, cid)).json()
    assert r["status"] == "done", r
    step = next(st for st in r["steps"] if st["op"] == "transfer.book")
    assert step["attempts"] == 2 and not step["result"].get("reconciled")
    assert len(STATE.transfer_bookings) == 1


def test_steps_carry_idempotency_keys_and_audit(api):
    cid = build_change(**LCC_MINI)
    run(api, cid, approve(api, cid))
    with db.session_scope() as s:
        steps = s.query(m.ExecutionStep).filter_by(change_id=cid).all()
        assert all(st.idempotency_key == idempotency_key(cid, st.seq, st.op) for st in steps)
        actions = {a.action for a in s.query(m.AuditEntry).filter_by(change_id=cid)}
    assert {"change.executing", "step.done", "change.done"} <= actions


def test_children_need_a_date_of_birth_to_ticket():
    from grouppilot.safewrite.execute import StepFailed, _passengers

    child = m.Traveller(id="c1", trip_id="t", household_id="h", origin="DEL",
                        data={"full_name": "Aarav Sharma", "pax_type": "child"})
    with pytest.raises(StepFailed, match="date of birth"):
        _passengers([child], {})
    child.data = {**child.data, "date_of_birth": "2018-05-02"}
    assert _passengers([child], {})[0]["DateOfBirth"] == "2018-05-02"


def test_audit_says_reconciled_not_booked_after_a_5xx(api):
    cid = build_change(**LCC_MINI)
    STATE.fail_switches.append(FailSwitch("Hotel.Book", "error"))
    assert run(api, cid, approve(api, cid)).json()["status"] == "done"
    with db.session_scope() as s:
        rec = [a.detail for a in s.query(m.AuditEntry).filter_by(change_id=cid, action="step.reconciled")]
    assert [r["outcome"] for r in rec] == ["reconciled: not booked, retrying"]
