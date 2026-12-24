"""TBO client. The same calls work against the mock server, TBO's sandbox or live TBO: only the base URLs
and credentials in settings change."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import httpx

from ..config import Settings, get_settings

AIR = "/BookingEngineService_Air/AirService.svc/rest"
SHARED = "/SharedServices/SharedData.svc/rest"
HOTEL = "/TBOHolidays_HotelAPI"
TRANSFER = "/TransferAPI"
EXPERIENCE = "/ExperienceAPI"  # ours


class TboError(RuntimeError):
    """TBO answered with an error. `code` is TBO's ErrorCode (Air) or Status.Code (Hotel, Transfer), or the HTTP
    status for a server error; `raw` is the whole response for the audit log."""

    def __init__(self, method: str, message: str, raw: dict[str, Any] | None = None, code: int | None = None) -> None:
        super().__init__(f"TBO {method}: {message}")
        self.method = method
        self.raw = raw or {}
        self.code = code


class TboTimeout(TboError):
    """No answer (a read timeout or HTTP 504). The call may or may not have happened inside TBO: reconcile with
    GetBookingDetails / BookingDetail before any retry. TBO has no idempotency keys."""


# Air ErrorCodes we branch on.
AIR_TOKEN_EXPIRED = 6
AIR_NOT_FOUND = 13


class TboClient:
    def __init__(self, settings: Settings | None = None, http: httpx.Client | None = None) -> None:
        self.s = settings or get_settings()
        self.http = http or httpx.Client(timeout=30)
        self._token: str | None = None
        self._token_day: date | None = None

    # plumbing -------------------------------------------------------------
    def _post(self, base: str, path: str, body: dict[str, Any], method: str = "") -> dict[str, Any]:
        name = method or path.rsplit("/", 1)[-1]
        try:
            r = self.http.post(f"{base}{path}", json=body)
        except httpx.TimeoutException as e:
            raise TboTimeout(name, "no answer (timed out); outcome unknown") from e
        if r.status_code == 504:
            raise TboTimeout(name, "gateway timeout; outcome unknown", _json(r), code=504)
        if r.status_code >= 400:
            raise TboError(name, f"HTTP {r.status_code}", _json(r), code=r.status_code)
        return r.json()

    def token(self) -> str:
        today = datetime.now().date()
        if self._token and self._token_day == today:
            return self._token
        data = self._post(self.s.tbo_air_base_url, f"{SHARED}/Authenticate", {
            "ClientId": self.s.tbo_client_id, "UserName": self.s.tbo_username,
            "Password": self.s.tbo_password, "EndUserIp": self.s.tbo_end_user_ip,
        }, "Authenticate")
        if data.get("Status") != 1 or not data.get("TokenId"):
            raise TboError("Authenticate", str(data.get("Error")), data)
        self._token, self._token_day = data["TokenId"], today
        return self._token

    def _air(self, method: str, body: dict[str, Any]) -> dict[str, Any]:
        """Returns TBO's `Response` object when ResponseStatus is 1. Book and Ticket can succeed with
        IsPriceChanged true and nothing booked: callers check the inner Response."""
        body = {"EndUserIp": self.s.tbo_end_user_ip, "TokenId": self.token(), **body}
        path = f"{AIR}/{method}"
        data = self._post(self.s.tbo_air_base_url, path, body, f"Air.{method}")
        resp = data.get("Response", {})
        if resp.get("ResponseStatus") != 1 and resp.get("Error", {}).get("ErrorCode") == AIR_TOKEN_EXPIRED:
            self._token = None  # authenticate once more and retry: nothing happened on an expired token
            body["TokenId"] = self.token()
            data = self._post(self.s.tbo_air_base_url, path, body, f"Air.{method}")
            resp = data.get("Response", {})
        if resp.get("ResponseStatus") != 1:
            err = resp.get("Error", {})
            raise TboError(f"Air.{method}", err.get("ErrorMessage", "unknown error"), data, code=err.get("ErrorCode"))
        return resp

    def _status(self, base: str, path: str, body: dict[str, Any], method: str,
                ok: tuple[int, ...] = (200,)) -> dict[str, Any]:
        """Hotel and Transfer calls answer {"Status": {"Code", "Description"}}. Anything outside `ok` raises."""
        data = self._post(base, path, body, method)
        status = data.get("Status", {})
        if status.get("Code") not in ok:
            raise TboError(method, status.get("Description", "unknown error"), data, code=status.get("Code"))
        return data

    def _hotel(self, method: str, body: dict[str, Any], ok: tuple[int, ...] = (200,)) -> dict[str, Any]:
        return self._status(self.s.tbo_hotel_base_url, f"{HOTEL}/{method}", body, f"Hotel.{method}", ok)

    def _transfer(self, method: str, body: dict[str, Any], ok: tuple[int, ...] = (200,)) -> dict[str, Any]:
        return self._status(self.s.tbo_hotel_base_url, f"{TRANSFER}/{method}", body, f"Transfer.{method}", ok)

    def _experience(self, method: str, body: dict[str, Any], ok: tuple[int, ...] = (200,)) -> dict[str, Any]:
        return self._status(self.s.tbo_hotel_base_url, f"{EXPERIENCE}/{method}", body, f"Experience.{method}", ok)

    # air ------------------------------------------------------------------
    def air_search(self, origin: str, destination: str, day: date, adults: int, children: int = 0,
                   infants: int = 0) -> dict[str, Any]:
        return self._air("Search", {
            "AdultCount": adults, "ChildCount": children, "InfantCount": infants,
            "DirectFlight": False, "OneStopFlight": False, "JourneyType": 1, "PreferredAirlines": None,
            "Segments": [{"Origin": origin, "Destination": destination, "FlightCabinClass": 1,
                          "PreferredDepartureTime": f"{day.isoformat()}T00:00:00",
                          "PreferredArrivalTime": f"{day.isoformat()}T00:00:00"}],
            "Sources": None,
        })

    def fare_quote(self, trace_id: str, result_index: str) -> dict[str, Any]:
        return self._air("FareQuote", {"TraceId": trace_id, "ResultIndex": result_index})

    def air_book(self, trace_id: str, result_index: str, passengers: list[dict[str, Any]]) -> dict[str, Any]:
        """Hold a full-service fare (TBO refuses LCC here: LCC is ticketed directly). Returns TBO's Response;
        check Response.Response.IsPriceChanged before trusting the PNR."""
        return self._air("Book", {"TraceId": trace_id, "ResultIndex": result_index, "Passengers": passengers})

    def air_ticket_held(self, trace_id: str | None, pnr: str, booking_id: int,
                        accept_price_change: bool = False) -> dict[str, Any]:
        """Ticket a held full-service PNR."""
        body: dict[str, Any] = {"PNR": pnr, "BookingId": booking_id, "IsPriceChangeAccepted": accept_price_change}
        if trace_id:
            body["TraceId"] = trace_id
        return self._air("Ticket", body)

    def air_ticket_lcc(self, trace_id: str, result_index: str, passengers: list[dict[str, Any]],
                       accept_price_change: bool = False) -> dict[str, Any]:
        """Book and ticket a low-cost fare in one call. Money is committed: reconcile before any retry."""
        return self._air("Ticket", {"TraceId": trace_id, "ResultIndex": result_index, "Passengers": passengers,
                                    "IsPriceChangeAccepted": accept_price_change})

    def air_booking_details(self, booking_id: int | None = None, pnr: str | None = None, trace_id: str | None = None,
                            result_index: str | None = None) -> dict[str, Any] | None:
        """Look a booking up by BookingId, PNR, or the TraceId and ResultIndex it was made from. None if TBO has
        no such booking (ErrorCode 13): the earlier call did not happen."""
        body = {k: v for k, v in {"BookingId": booking_id, "PNR": pnr, "TraceId": trace_id,
                                  "ResultIndex": result_index}.items() if v is not None}
        try:
            return self._air("GetBookingDetails", body)
        except TboError as e:
            if e.code == AIR_NOT_FOUND and not isinstance(e, TboTimeout):
                return None
            raise

    def air_release_pnr(self, booking_id: int, source: int) -> dict[str, Any]:
        return self._air("ReleasePNRRequest", {"BookingId": booking_id, "Source": source})

    def air_cancellation_charges(self, booking_id: int, request_type: int = 1,
                                 ticket_ids: list[int] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"BookingId": booking_id, "RequestType": request_type}
        if ticket_ids:
            body["TicketId"] = ticket_ids
        return self._air("GetCancellationCharges", body)

    def air_send_change_request(self, booking_id: int, request_type: int, cancellation_type: int,
                                ticket_ids: list[int] | None = None, remarks: str = "") -> dict[str, Any]:
        body: dict[str, Any] = {"BookingId": booking_id, "RequestType": request_type,
                                "CancellationType": cancellation_type, "Remarks": remarks}
        if ticket_ids:
            body["TicketId"] = ticket_ids
        return self._air("SendChangeRequest", body)

    def air_change_request_status(self, change_request_id: int) -> dict[str, Any]:
        return self._air("GetChangeRequestStatus", {"ChangeRequestId": change_request_id})

    # hotel ----------------------------------------------------------------
    def hotel_codes(self, city_code: str) -> list[dict[str, Any]]:
        return self._hotel("TBOHotelCodeList", {"CityCode": city_code, "IsDetailedResponse": False}).get("Hotels", [])

    def hotel_details(self, codes: list[str]) -> list[dict[str, Any]]:
        return self._hotel("HotelDetails", {"Hotelcodes": ",".join(codes), "Language": "EN"}).get("HotelDetails", [])

    def hotel_search(self, codes: list[str], check_in: date, check_out: date, rooms: int, adults_per_room: int = 2,
                     refundable_only: bool = False) -> dict[str, Any]:
        """Code 201 means no rooms for these criteria: returned as an empty HotelResult, not an error."""
        data = self._hotel("Search", {
            "CheckIn": check_in.isoformat(), "CheckOut": check_out.isoformat(), "HotelCodes": ",".join(codes),
            "GuestNationality": "IN",
            "PaxRooms": [{"Adults": adults_per_room, "Children": 0, "ChildrenAges": []} for _ in range(rooms)],
            "ResponseTime": 23.0, "IsDetailedResponse": True,
            "Filters": {"Refundable": refundable_only, "NoOfRooms": 0, "MealType": "All"},
        }, ok=(200, 201))
        return data if data["Status"]["Code"] == 200 else {**data, "HotelResult": []}

    def hotel_prebook(self, booking_code: str) -> dict[str, Any]:
        """Re-price one rate. Raises TboError with code 201 when the room is no longer available."""
        return self._hotel("PreBook", {"BookingCode": booking_code, "PaymentMode": "Limit"})

    def hotel_book(self, booking_code: str, customers: list[dict[str, Any]], reference_id: str, total_fare: float,
                   email: str, phone: str) -> dict[str, Any]:
        """Book and voucher. reference_id is our idempotency handle: BookingDetail finds the booking by it after
        a timeout. Raises TboError with code 409 if the price moved (raw TotalFare is the new price) or 410 if
        sold out."""
        return self._hotel("Book", {
            "BookingCode": booking_code, "CustomerDetails": customers, "ClientReferenceId": reference_id,
            "BookingReferenceId": reference_id, "TotalFare": total_fare, "EmailId": email, "PhoneNumber": phone,
            "BookingType": "Voucher", "PaymentMode": "Limit",
        })

    def hotel_booking_detail(self, reference_id: str | None = None,
                             confirmation: str | None = None) -> dict[str, Any] | None:
        """None when TBO has no such booking (404): the earlier Book did not happen."""
        body = {"BookingReferenceId": reference_id} if reference_id else {"ConfirmationNumber": confirmation}
        data = self._hotel("BookingDetail", body, ok=(200, 404))
        return data if data["Status"]["Code"] == 200 else None

    def hotel_cancel(self, confirmation: str) -> dict[str, Any]:
        return self._hotel("Cancel", {"ConfirmationNumber": confirmation})

    # transfers ------------------------------------------------------------
    def transfer_search(self, city_code: str, day: date, pax: int) -> dict[str, Any]:
        return self._transfer("Search", {
            "CityCode": city_code, "TransferDate": day.isoformat(), "PaxCount": pax,
            "PickUp": {"Type": "Airport"}, "DropOff": {"Type": "HotelZone"},
        })

    def transfer_book(self, code: str, day: date, pickup_time: str, pax: int, lead: dict[str, Any],
                      reference_id: str, total_fare: float | None = None) -> dict[str, Any]:
        """Raises TboError with code 409 if the price moved, 410 if sold out."""
        body: dict[str, Any] = {"TransferCode": code, "TransferDate": day.isoformat(), "PickUpTime": pickup_time,
                                "PaxCount": pax, "LeadPax": lead, "ClientReferenceId": reference_id}
        if total_fare is not None:
            body["TotalFare"] = total_fare
        return self._transfer("Book", body)

    def transfer_booking_detail(self, reference_id: str | None = None,
                                booking_id: str | None = None) -> dict[str, Any] | None:
        """None when there is no such booking (404)."""
        body = {"ClientReferenceId": reference_id} if reference_id else {"BookingId": booking_id}
        data = self._transfer("BookingDetail", body, ok=(200, 404))
        return data if data["Status"]["Code"] == 200 else None

    def transfer_cancel(self, booking_id: str) -> dict[str, Any]:
        return self._transfer("Cancel", {"BookingId": booking_id})

    # experiences (our own shape, not TBO's) ---------------------------------
    def experience_search(self, city_code: str, day: date, pax: int) -> dict[str, Any]:
        return self._experience("Search", {"CityCode": city_code, "ExperienceDate": day.isoformat(), "PaxCount": pax})

    def experience_book(self, code: str, day: date, pax: int, reference_id: str,
                        total_fare: float | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"ExperienceCode": code, "ExperienceDate": day.isoformat(), "PaxCount": pax,
                                "ClientReferenceId": reference_id}
        if total_fare is not None:
            body["TotalFare"] = total_fare
        return self._experience("Book", body)

    def experience_booking_detail(self, reference_id: str) -> dict[str, Any] | None:
        data = self._experience("BookingDetail", {"ClientReferenceId": reference_id}, ok=(200, 404))
        return data if data["Status"]["Code"] == 200 else None

    def experience_cancel(self, booking_id: str) -> dict[str, Any]:
        return self._experience("Cancel", {"BookingId": booking_id})


def _json(r: httpx.Response) -> dict[str, Any]:
    try:
        data = r.json()
    except ValueError:
        return {"body": r.text[:500]}
    return data if isinstance(data, dict) else {"body": data}


_client: TboClient | None = None


def get_tbo() -> TboClient:
    global _client
    if _client is None:
        _client = TboClient()
    return _client


def set_tbo(client: TboClient | None) -> None:
    """Tests point GroupPilot at an in-process mock with this."""
    global _client
    _client = client
