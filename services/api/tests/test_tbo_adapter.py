"""The TBO adapter's write side against the in-process mock: typed errors, timeouts as "outcome unknown",
and the lookups the safe write layer reconciles with."""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from grouppilot.adapters.tbo import TboClient, TboError, TboTimeout, get_tbo

DAY = date(2027, 1, 14)


def fail(endpoint: str, mode: str, amount: int = 0) -> None:
    r = get_tbo().http.post("/sim/fail-next", json={"endpoint": endpoint, "mode": mode, "amount": amount})
    assert r.json()["ok"]


def pax(n: int) -> list[dict]:
    return [{"Title": "Mr", "FirstName": f"Guest{i}", "LastName": "Shah", "PaxType": 1, "Gender": 1,
             "IsLeadPax": i == 0, "ContactNo": "9800000000", "Email": "x@example.com"} for i in range(n)]


def offer(lcc: bool, n: int = 2) -> tuple[str, dict]:
    r = get_tbo().air_search("BOM", "GOI", DAY, adults=n)
    return r["TraceId"], next(x for x in r["Results"][0] if x["IsLCC"] is lcc)


def test_hold_then_ticket():
    tbo = get_tbo()
    trace, res = offer(lcc=False)
    held = tbo.air_book(trace, res["ResultIndex"], pax(2))["Response"]
    assert held["IsPriceChanged"] is False and held["PNR"]
    t = tbo.air_ticket_held(trace, held["PNR"], held["BookingId"])
    assert t["Response"]["FlightItinerary"]["Status"] == "Ticketed"
    assert tbo.air_booking_details(booking_id=held["BookingId"])["FlightItinerary"]["Status"] == "Ticketed"


def test_lcc_cannot_hold():
    trace, res = offer(lcc=True)
    with pytest.raises(TboError, match="ticketed directly"):
        get_tbo().air_book(trace, res["ResultIndex"], pax(2))


def test_ticket_timeout_is_outcome_unknown_and_reconciles():
    tbo = get_tbo()
    trace, res = offer(lcc=True)
    fail("Air.Ticket", "timeout_after_commit")
    with pytest.raises(TboTimeout):
        tbo.air_ticket_lcc(trace, res["ResultIndex"], pax(2))
    found = tbo.air_booking_details(trace_id=trace, result_index=res["ResultIndex"])
    assert found["FlightItinerary"]["Status"] == "Ticketed"


def test_server_error_is_not_a_timeout():
    trace, res = offer(lcc=True)
    fail("Air.Ticket", "error")
    with pytest.raises(TboError) as e:
        get_tbo().air_ticket_lcc(trace, res["ResultIndex"], pax(2))
    assert not isinstance(e.value, TboTimeout) and e.value.code == 500


def test_price_change_comes_back_unbooked():
    trace, res = offer(lcc=True)
    fail("Air.Ticket", "price_move", amount=700)
    r = get_tbo().air_ticket_lcc(trace, res["ResultIndex"], pax(2))
    assert r["Response"]["IsPriceChanged"] is True
    assert get_tbo().air_booking_details(trace_id=trace, result_index=res["ResultIndex"]) is None


def test_release_and_change_request():
    tbo = get_tbo()
    trace, res = offer(lcc=False)
    held = tbo.air_book(trace, res["ResultIndex"], pax(2))["Response"]
    assert tbo.air_release_pnr(held["BookingId"], source=4)["Status"] == "Released"
    trace, res = offer(lcc=True)
    it = tbo.air_ticket_lcc(trace, res["ResultIndex"], pax(2))["Response"]["FlightItinerary"]
    charges = tbo.air_cancellation_charges(it["BookingId"])
    assert charges["CancellationCharge"] > 0
    cr = tbo.air_send_change_request(it["BookingId"], request_type=1, cancellation_type=3, remarks="test")
    cr_id = cr["TicketCRInfo"][0]["ChangeRequestId"]
    assert tbo.air_change_request_status(cr_id)["ChangeRequestStatus"] == 1


def hotel_rate(rooms: int = 2) -> dict:
    r = get_tbo().hotel_search(["1000101"], DAY, date(2027, 1, 16), rooms)
    return next(x for x in r["HotelResult"][0]["Rooms"] if x["IsRefundable"])


def customers(n: int) -> list[dict]:
    return [{"CustomerNames": [{"Title": "Mr", "FirstName": f"G{i}", "LastName": "Rao", "Type": "Adult"}]}
            for i in range(n)]


def test_hotel_book_detail_cancel():
    tbo = get_tbo()
    rate = hotel_rate()
    assert tbo.hotel_booking_detail(reference_id="gp-1") is None
    b = tbo.hotel_book(rate["BookingCode"], customers(2), "gp-1", rate["TotalFare"], "x@example.com", "9800000000")
    assert b["BookingStatus"] == "Confirmed"
    assert tbo.hotel_booking_detail(reference_id="gp-1")["BookingDetail"]["ConfirmationNumber"] == b["ConfirmationNumber"]
    assert tbo.hotel_cancel(b["ConfirmationNumber"])["CancellationCharge"] == 0


def test_hotel_price_move_and_timeout():
    tbo = get_tbo()
    rate = hotel_rate()
    fail("Hotel.Book", "price_move", amount=1500)
    with pytest.raises(TboError) as e:
        tbo.hotel_book(rate["BookingCode"], customers(2), "gp-2", rate["TotalFare"], "x@example.com", "98")
    assert e.value.code == 409 and e.value.raw["TotalFare"] == pytest.approx(rate["TotalFare"] + 1500)
    fail("Hotel.Book", "timeout_after_commit")
    with pytest.raises(TboTimeout):
        tbo.hotel_book(rate["BookingCode"], customers(2), "gp-3", rate["TotalFare"], "x@example.com", "98")
    assert tbo.hotel_booking_detail(reference_id="gp-3")["BookingDetail"]["BookingStatus"] == "Confirmed"


def test_hotel_search_empty_and_prebook_gone():
    tbo = get_tbo()
    assert tbo.hotel_search(["1000104"], DAY, date(2027, 1, 16), rooms=40)["HotelResult"] == []
    big = tbo.hotel_search(["1000104"], DAY, date(2027, 1, 16), rooms=12)["HotelResult"][0]["Rooms"][0]
    tbo.hotel_book(big["BookingCode"], customers(12), "all", big["TotalFare"], "x@example.com", "98")
    with pytest.raises(TboError) as e:
        tbo.hotel_prebook(big["BookingCode"])
    assert e.value.code == 201


def test_transfer_book_detail_cancel():
    tbo = get_tbo()
    assert tbo.transfer_booking_detail(reference_id="tr-1") is None
    b = tbo.transfer_book("GOI-TT12", DAY, "13:30", 20, {"FirstName": "Asha", "LastName": "Iyer"}, "tr-1", 9000)
    assert tbo.transfer_booking_detail(reference_id="tr-1")["BookingDetail"]["VehiclesBooked"] == 2
    assert tbo.transfer_cancel(b["BookingId"])["CancellationCharge"] == 0
    fail("Transfer.Book", "sold_out")
    with pytest.raises(TboError) as e:
        tbo.transfer_book("GOI-TT12", DAY, "13:30", 20, {"FirstName": "A", "LastName": "I"}, "tr-2")
    assert e.value.code == 410


def test_network_timeout_is_outcome_unknown():
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client = TboClient(http=httpx.Client(transport=httpx.MockTransport(boom)))
    client._token, client._token_day = "t", date.today()
    with pytest.raises(TboTimeout):
        client.hotel_cancel("HB1")
