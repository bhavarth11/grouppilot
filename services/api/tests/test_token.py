from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from grouppilot.contracts.change import ChangeDiff, Op
from grouppilot.safewrite import token as tk

NOW = datetime(2026, 12, 20, 10, 0)


def diff(total: int = 100_00) -> ChangeDiff:
    return ChangeDiff(change_id="chg_1", trip_id="t", base_version=3, kind="book_quote", summary="x",
                      ops=[Op(seq=1, op="hotel.book", reversible=True)], money=[], total_charge_paise=total,
                      total_refund_paise=0, expires_at=NOW + timedelta(hours=1))


def test_round_trip():
    t = tk.issue(diff(), 3, 15, "agent", now=NOW)
    assert tk.verify(t.token, diff(), 3, now=NOW + timedelta(minutes=5))["by"] == "agent"


@pytest.mark.parametrize("mutate, msg", [
    (lambda d, v: (diff(total=101_00), v), "edited"),
    (lambda d, v: (d, 4), "trip has changed"),
])
def test_rejects_changes(mutate, msg):
    t = tk.issue(diff(), 3, 15, "agent", now=NOW)
    d2, v2 = mutate(diff(), 3)
    with pytest.raises(tk.TokenError, match=msg):
        tk.verify(t.token, d2, v2, now=NOW)


def test_expiry_and_tamper():
    t = tk.issue(diff(), 3, 15, "agent", now=NOW)
    with pytest.raises(tk.TokenError, match="expired"):
        tk.verify(t.token, diff(), 3, now=NOW + timedelta(minutes=16))
    v, p, s = t.token.split(".")
    with pytest.raises(tk.TokenError, match="signature"):
        tk.verify(f"{v}.{p}.{s[:-2]}AA", diff(), 3, now=NOW)
