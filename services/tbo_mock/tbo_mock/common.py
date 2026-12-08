"""Helpers shared by the mock's routers."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from .state import STATE

NOT_BUILT = "Not built yet. Owned by builder 1 (safe write layer); see docs/workstreams/builder-1-safe-write.md"


def air_error(code: int, message: str, trace_id: str | None = None) -> dict[str, Any]:
    """TBO Air wraps errors in Response.Error with ResponseStatus != 1."""
    return {
        "Response": {
            "ResponseStatus": 2,
            "TraceId": trace_id,
            "Error": {"ErrorCode": code, "ErrorMessage": message},
        }
    }


def hotel_error(code: int, message: str) -> dict[str, Any]:
    return {"Status": {"Code": code, "Description": message}}


def token_error(token: str | None) -> dict[str, Any] | None:
    """TBO Air calls carry a TokenId from Authenticate, valid until midnight."""
    if STATE.token_valid(token):
        return None
    return air_error(6, "Invalid or expired TokenId. Call Authenticate again.")


def maybe_fail(endpoint: str) -> None:
    """Apply an 'error' failure switch: the call fails with HTTP 500 before anything happens."""
    if STATE.take_switch(endpoint, modes=("error",)):
        raise HTTPException(status_code=500, detail={"error": f"Injected failure on {endpoint}"})
