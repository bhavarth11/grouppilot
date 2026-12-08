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


class TboError(RuntimeError):
    def __init__(self, method: str, message: str, raw: dict[str, Any] | None = None) -> None:
        super().__init__(f"TBO {method}: {message}")
        self.method = method
        self.raw = raw or {}


class TboClient:
    def __init__(self, settings: Settings | None = None, http: httpx.Client | None = None) -> None:
        self.s = settings or get_settings()
        self.http = http or httpx.Client(timeout=30)
        self._token: str | None = None
        self._token_day: date | None = None

    # plumbing -------------------------------------------------------------
    def _post(self, base: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        r = self.http.post(f"{base}{path}", json=body)
        r.raise_for_status()
        return r.json()

    def token(self) -> str:
        today = datetime.now().date()
        if self._token and self._token_day == today:
            return self._token
        data = self._post(self.s.tbo_air_base_url, f"{SHARED}/Authenticate", {
            "ClientId": self.s.tbo_client_id, "UserName": self.s.tbo_username,
            "Password": self.s.tbo_password, "EndUserIp": self.s.tbo_end_user_ip,
        })
        if data.get("Status") != 1 or not data.get("TokenId"):
            raise TboError("Authenticate", str(data.get("Error")), data)
        self._token, self._token_day = data["TokenId"], today
        return self._token

    def _air(self, method: str, body: dict[str, Any]) -> dict[str, Any]:
        body = {"EndUserIp": self.s.tbo_end_user_ip, "TokenId": self.token(), **body}
        data = self._post(self.s.tbo_air_base_url, f"{AIR}/{method}", body)
        resp = data.get("Response", {})
        if resp.get("ResponseStatus") != 1:
            err = resp.get("Error", {})
            if err.get("ErrorCode") == 6:  # token expired: authenticate once more and retry
                self._token = None
                body["TokenId"] = self.token()
                data = self._post(self.s.tbo_air_base_url, f"{AIR}/{method}", body)
                resp = data.get("Response", {})
                if resp.get("ResponseStatus") == 1:
                    return resp
            raise TboError(method, err.get("ErrorMessage", "unknown error"), data)
        return resp

    def _hotel(self, method: str, body: dict[str, Any]) -> dict[str, Any]:
        data = self._post(self.s.tbo_hotel_base_url, f"{HOTEL}/{method}", body)
        status = data.get("Status", {})
        if status.get("Code") not in (200, 201):
            raise TboError(f"Hotel.{method}", status.get("Description", "unknown error"), data)
        return data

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

    # hotel ----------------------------------------------------------------
    def hotel_codes(self, city_code: str) -> list[dict[str, Any]]:
        return self._hotel("TBOHotelCodeList", {"CityCode": city_code, "IsDetailedResponse": False}).get("Hotels", [])

    def hotel_details(self, codes: list[str]) -> list[dict[str, Any]]:
        return self._hotel("HotelDetails", {"Hotelcodes": ",".join(codes), "Language": "EN"}).get("HotelDetails", [])

    def hotel_search(self, codes: list[str], check_in: date, check_out: date, rooms: int, adults_per_room: int = 2,
                     refundable_only: bool = False) -> dict[str, Any]:
        return self._hotel("Search", {
            "CheckIn": check_in.isoformat(), "CheckOut": check_out.isoformat(), "HotelCodes": ",".join(codes),
            "GuestNationality": "IN",
            "PaxRooms": [{"Adults": adults_per_room, "Children": 0, "ChildrenAges": []} for _ in range(rooms)],
            "ResponseTime": 23.0, "IsDetailedResponse": True,
            "Filters": {"Refundable": refundable_only, "NoOfRooms": 0, "MealType": "All"},
        })

    def hotel_prebook(self, booking_code: str) -> dict[str, Any]:
        return self._hotel("PreBook", {"BookingCode": booking_code, "PaymentMode": "Limit"})

    # transfers ------------------------------------------------------------
    def transfer_search(self, city_code: str, day: date, pax: int) -> dict[str, Any]:
        data = self._post(self.s.tbo_hotel_base_url, f"{TRANSFER}/Search", {
            "CityCode": city_code, "TransferDate": day.isoformat(), "PaxCount": pax,
            "PickUp": {"Type": "Airport"}, "DropOff": {"Type": "HotelZone"},
        })
        if data.get("Status", {}).get("Code") != 200:
            raise TboError("Transfer.Search", str(data.get("Status")), data)
        return data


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
