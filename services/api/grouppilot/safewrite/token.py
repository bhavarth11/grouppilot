"""Approval tokens: "v1." + base64url(payload) + "." + base64url(HMAC-SHA256(secret, payload)).

A token is bound to one change, the SHA-256 of its canonical diff, the exact rupee total, and the trip
version it was built on. Any change to any of those makes the token useless.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from ..config import get_settings
from ..contracts.change import ApprovalToken, ChangeDiff


class TokenError(ValueError):
    pass


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()


def diff_sha256(diff: ChangeDiff) -> str:
    return hashlib.sha256(canonical(diff.model_dump(mode="json"))).hexdigest()


def _sign(payload: bytes, secret: str | None = None) -> bytes:
    return hmac.new((secret or get_settings().approval_secret).encode(), payload, hashlib.sha256).digest()


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def issue(diff: ChangeDiff, trip_version: int, ttl_minutes: int, approver: str, now: datetime | None = None
          ) -> ApprovalToken:
    exp = (now or _now()) + timedelta(minutes=ttl_minutes)
    body = {"cid": diff.change_id, "h": diff_sha256(diff), "amt": diff.total_charge_paise, "ver": trip_version,
            "exp": int(exp.replace(tzinfo=UTC).timestamp()), "by": approver}
    payload = canonical(body)
    token = f"v1.{_b64(payload)}.{_b64(_sign(payload))}"
    return ApprovalToken(token=token, change_id=diff.change_id, diff_sha256=body["h"],
                         total_charge_paise=diff.total_charge_paise, trip_version=trip_version, expires_at=exp)


def verify(token: str, diff: ChangeDiff, trip_version: int, now: datetime | None = None) -> dict[str, Any]:
    """Return the token's payload, or raise TokenError saying exactly why it no longer holds."""
    try:
        version, p64, s64 = token.split(".")
    except ValueError as e:
        raise TokenError("Malformed token") from e
    if version != "v1":
        raise TokenError("Unknown token version")
    payload = _unb64(p64)
    if not hmac.compare_digest(_unb64(s64), _sign(payload)):
        raise TokenError("Bad signature")
    body = json.loads(payload)
    if body["cid"] != diff.change_id:
        raise TokenError("Token is for a different change")
    if body["h"] != diff_sha256(diff):
        raise TokenError("The change has been edited since it was approved")
    if body["amt"] != diff.total_charge_paise:
        raise TokenError("The total has changed since it was approved")
    if body["ver"] != trip_version:
        raise TokenError("The trip has changed since this was approved")
    if datetime.fromtimestamp(body["exp"], UTC).replace(tzinfo=None) < (now or _now()):
        raise TokenError("Approval expired")
    return body
