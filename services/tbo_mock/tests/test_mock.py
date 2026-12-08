"""The mock keeps TBO's real limits: 9 passengers per search, at most 9 seats shown, LCC fares can't be held,
PreBook can move the price."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from tbo_mock.app import app
from tbo_mock.state import STATE

AIR = "/BookingEngineService_Air/AirService.svc/rest"


@pytest.fixture
def c():
    STATE.reset()
    with TestClient(app) as client:
        yield client


def token(c: TestClient) -> str:
    r = c.post("/SharedServices/SharedData.svc/rest/Authenticate",
               json={"ClientId": "x", "UserName": "demo", "Password": "demo", "EndUserIp": "1.1.1.1"}).json()
    return r["TokenId"]


def search(c: TestClient, adults: int, tok: str | None = None, origin: str = "BOM") -> dict:
    return c.post(f"{AIR}/Search", json={
        "EndUserIp": "1.1.1.1", "TokenId": tok or token(c), "AdultCount": adults, "ChildCount": 0, "InfantCount": 0,
        "JourneyType": 1, "Segments": [{"Origin": origin, "Destination": "GOI", "FlightCabinClass": 2,
                                        "PreferredDepartureTime": "2027-01-14T00:00:00"}]}).json()["Response"]


def test_search_caps_at_nine(c):
    r = search(c, 9)
    assert r["ResponseStatus"] == 1
    for res in r["Results"][0]:
        assert res["Segments"][0][0]["NoOfSeatAvailable"] <= 9
    assert search(c, 12)["ResponseStatus"] != 1


def test_lcc_flag_and_hold(c):
    results = search(c, 2)["Results"][0]
    assert {r["IsLCC"] for r in results} == {True, False}
    fsc = [r for r in results if not r["IsLCC"]]
    assert all(r.get("LastTicketDate") for r in fsc)


def test_bad_token_rejected(c):
    r = search(c, 2, tok="nope")
    assert r["ResponseStatus"] != 1


def test_prebook_price_move(c):
    body = {"CityCode": "GOA-IN"}
    codes = [h["HotelCode"] for h in c.post("/TBOHolidays_HotelAPI/TBOHotelCodeList", json=body).json()["Hotels"]]
    res = c.post("/TBOHolidays_HotelAPI/Search", json={
        "CheckIn": date(2027, 1, 14).isoformat(), "CheckOut": date(2027, 1, 16).isoformat(),
        "HotelCodes": ",".join(codes), "GuestNationality": "IN",
        "PaxRooms": [{"Adults": 2, "Children": 0, "ChildrenAges": []}] * 2,
        "ResponseTime": 20, "IsDetailedResponse": True, "Filters": {"Refundable": False, "NoOfRooms": 0},
    }).json()
    code = res["HotelResult"][0]["Rooms"][0]["BookingCode"]
    before = res["HotelResult"][0]["Rooms"][0]["TotalFare"]
    c.post("/sim/fail-next", json={"endpoint": "Hotel.PreBook", "mode": "price_move", "amount": 2400})
    pb = c.post("/TBOHolidays_HotelAPI/PreBook", json={"BookingCode": code, "PaymentMode": "Limit"}).json()
    assert pb["HotelResult"][0]["Rooms"][0]["TotalFare"] == pytest.approx(before + 2400)
