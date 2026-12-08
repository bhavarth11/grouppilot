"""Money helpers. Amounts are integer paise everywhere; this only formats them for people."""

from __future__ import annotations

import re


def inr(paise: int) -> str:
    """Rupees with Indian digit grouping: 48500000 paise -> ₹4,85,000."""
    rupees = round(paise / 100)
    sign, s = ("-" if rupees < 0 else ""), str(abs(rupees))
    if len(s) > 3:
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", s[:-3])
        s = f"{head},{s[-3:]}"
    return f"{sign}₹{s}"
