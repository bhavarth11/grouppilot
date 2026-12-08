"""Helpers shared by the mock's routers."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from .state import STATE, WRITE_MODES, FailSwitch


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


def write_switch(endpoint: str) -> FailSwitch | None:
    """For write calls: apply 'error' now, and hand back any other armed switch for the handler to apply.

    The handler applies "sold_out" and "price_move" before committing, and "timeout_after_commit" (through
    `timeout_after_commit`) after committing.
    """
    maybe_fail(endpoint)
    return STATE.take_switch(endpoint, modes=WRITE_MODES)


def timeout_after_commit(endpoint: str, sw: FailSwitch | None) -> None:
    """The booking is already made inside 'TBO'; the caller never sees the answer.

    Over real HTTP this is a read timeout. The mock answers 504 so tests stay fast; the adapter treats both
    as "outcome unknown" and must reconcile with GetBookingDetails / BookingDetail before any retry.
    """
    if sw is not None and sw.mode == "timeout_after_commit":
        raise HTTPException(status_code=504, detail={"error": f"Gateway timeout on {endpoint} (injected after commit)"})
