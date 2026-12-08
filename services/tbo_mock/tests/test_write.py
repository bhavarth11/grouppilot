"""The mock's write side: every endpoint and every failure switch (error, timeout_after_commit, price_move,
sold_out), plus hold expiry, change requests and airline cancellations."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tbo_mock.app import app
from tbo_mock.state import STATE

AIR = "/BookingEngineService_Air/AirService.svc/rest"
HOTEL = "/TBOHolidays_HotelAPI"
TR = "/TransferAPI"


@pytest.fixture
def c():
    STATE.reset()
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def tok(c):
    return c.post("/SharedServices/SharedData.svc/rest/Authenticate",
                  json={"ClientId": "x", "UserName": "demo", "Password": "demo", "EndUserIp": "1.1.1.1"}).json()["TokenId"]


def fail(c, endpoint, mode, amount=0, times=1):
    assert c.post("/sim/fail-next", json={"endpoint": endpoint, "mode": mode, "amount": amount, "times": times}).json()["ok"]


def air(c, tok, method, **body):
    r = c.post(f"{AIR}/{method}", json={"EndUserIp": "1.1.1.1", "TokenId": tok, **body})
    return r


def search(c, tok, adults=2, origin="BOM", dest="GOI", day="2027-01-14"):
    r = air(c, tok, "Search", AdultCount=adults, ChildCount=0, InfantCount=0, JourneyType=1,
            Segments=[{"Origin": origin, "Destination": dest, "FlightCabinClass": 2,
                       "PreferredDepartureTime": f"{day}T00:00:00"}]).json()["Response"]
    assert r["ResponseStatus"] == 1
    return r


def pick(r, lcc):
    return next(x for x in r["Results"][0] if x["IsLCC"] is lcc)


def pax(n, fare_from=None):
    out = []
    for i in range(n):
        p = {"Title": "Mr", "FirstName": f"Guest{i}", "LastName": "Shah", "PaxType": 1, "Gender": 1,
             "IsLeadPax": i == 0, "ContactNo": "9800000000", "Email": "x@example.com"}
        if fare_from:
            per = fare_from["FareBreakdown"][0]
            p["Fare"] = {"BaseFare": per["BaseFare"] // per["PassengerCount"], "Tax": per["Tax"] // per["PassengerCount"]}
        out.append(p)
    return out


def hold(c, tok, n=2):
    r = search(c, tok, n)
    res = pick(r, False)
    b = air(c, tok, "Book", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(n, res)).json()
    return r, res, b["Response"]


def lcc_ticket(c, tok, n=2, **extra):
    r = search(c, tok, n)
    res = pick(r, True)
    return r, res, air(c, tok, "Ticket", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"],
                       Passengers=pax(n, res), **extra)


# --- Air: Book -------------------------------------------------------------------------------------------

def test_book_holds_full_service_fare(c, tok):
    _, res, b = hold(c, tok)
    assert b["ResponseStatus"] == 1
    inner = b["Response"]
    assert inner["PNR"] and inner["BookingId"] and inner["IsPriceChanged"] is False
    assert inner["FlightItinerary"]["Status"] == "Hold"
    assert inner["FlightItinerary"]["LastTicketDate"] == res["LastTicketDate"]


def test_book_rejects_lcc(c, tok):
    r = search(c, tok)
    res = pick(r, True)
    b = air(c, tok, "Book", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2)).json()
    assert b["Response"]["ResponseStatus"] != 1
    assert "ticketed directly" in b["Response"]["Error"]["ErrorMessage"]
    assert not STATE.bookings


def test_book_checks_passengers(c, tok):
    r = search(c, tok, 3)
    res = pick(r, False)
    b = air(c, tok, "Book", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2)).json()
    assert b["Response"]["ResponseStatus"] != 1
    two_leads = pax(3)
    two_leads[1]["IsLeadPax"] = True
    b = air(c, tok, "Book", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=two_leads).json()
    assert "IsLeadPax" in b["Response"]["Error"]["ErrorMessage"]


def test_book_error_switch(c, tok):
    r = search(c, tok)
    res = pick(r, False)
    fail(c, "Air.Book", "error")
    assert air(c, tok, "Book", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2)).status_code == 500
    assert not STATE.bookings


def test_book_timeout_after_commit_then_reconcile(c, tok):
    r = search(c, tok)
    res = pick(r, False)
    fail(c, "Air.Book", "timeout_after_commit")
    resp = air(c, tok, "Book", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2))
    assert resp.status_code == 504
    assert len(STATE.bookings) == 1  # it happened inside TBO
    d = air(c, tok, "GetBookingDetails", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"]).json()["Response"]
    assert d["ResponseStatus"] == 1 and d["FlightItinerary"]["Status"] == "Hold"


def test_book_price_move(c, tok):
    r = search(c, tok)
    res = pick(r, False)
    fail(c, "Air.Book", "price_move", amount=900)
    b = air(c, tok, "Book", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2, res)).json()
    inner = b["Response"]["Response"]
    assert inner["IsPriceChanged"] is True and not inner["PNR"]
    assert inner["FlightItinerary"]["Fare"]["PublishedFare"] > res["Fare"]["PublishedFare"]
    assert not STATE.bookings


def test_book_sold_out(c, tok):
    r = search(c, tok)
    res = pick(r, False)
    fail(c, "Air.Book", "sold_out")
    b = air(c, tok, "Book", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2)).json()
    assert b["Response"]["Error"]["ErrorCode"] == 11


def test_seats_run_out_for_real(c, tok):
    # AI663 BOM-GOI sells 18 seats a day: two PNRs of 9 fill it, a third search no longer shows it.
    for _ in range(2):
        r = search(c, tok, 9)
        res = next(x for x in r["Results"][0] if x["_FlightKey"].startswith("AI663"))
        b = air(c, tok, "Book", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(9)).json()
        assert b["Response"]["ResponseStatus"] == 1
    r = search(c, tok, 1)
    assert not any(x["_FlightKey"].startswith("AI663") for x in r["Results"][0])


# --- Air: Ticket -----------------------------------------------------------------------------------------

def test_ticket_held_pnr(c, tok):
    r, _, b = hold(c, tok)
    t = air(c, tok, "Ticket", TraceId=r["TraceId"], PNR=b["Response"]["PNR"], BookingId=b["Response"]["BookingId"]).json()
    it = t["Response"]["Response"]["FlightItinerary"]
    assert it["Status"] == "Ticketed"
    assert all(p["Ticket"]["TicketNumber"] for p in it["Passenger"])
    again = air(c, tok, "Ticket", PNR=b["Response"]["PNR"], BookingId=b["Response"]["BookingId"]).json()
    assert "already ticketed" in again["Response"]["Error"]["ErrorMessage"]


def test_lcc_books_and_tickets_in_one_call(c, tok):
    _, _, t = lcc_ticket(c, tok, 3)
    inner = t.json()["Response"]["Response"]
    assert inner["FlightItinerary"]["Status"] == "Ticketed"
    assert len(inner["FlightItinerary"]["Passenger"]) == 3


def test_fsc_cannot_ticket_without_hold(c, tok):
    r = search(c, tok)
    res = pick(r, False)
    t = air(c, tok, "Ticket", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2)).json()
    assert t["Response"]["ResponseStatus"] != 1


def test_ticket_error_switch(c, tok):
    fail(c, "Air.Ticket", "error")
    _, _, t = lcc_ticket(c, tok)
    assert t.status_code == 500 and not STATE.bookings


def test_ticket_timeout_after_commit_no_double_ticket_if_reconciled(c, tok):
    fail(c, "Air.Ticket", "timeout_after_commit")
    r, res, t = lcc_ticket(c, tok)
    assert t.status_code == 504
    d = air(c, tok, "GetBookingDetails", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"]).json()["Response"]
    assert d["FlightItinerary"]["Status"] == "Ticketed"
    assert len(STATE.bookings) == 1


def test_ticket_retry_without_reconcile_double_books(c, tok):
    """Why reconcile matters: TBO has no idempotency keys, so a blind retry tickets twice."""
    fail(c, "Air.Ticket", "timeout_after_commit")
    r, res, _ = lcc_ticket(c, tok)
    again = air(c, tok, "Ticket", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2, res))
    assert again.json()["Response"]["ResponseStatus"] == 1
    assert len(STATE.bookings) == 2


def test_lcc_ticket_price_move_and_accept(c, tok):
    fail(c, "Air.Ticket", "price_move", amount=700)
    r, res, t = lcc_ticket(c, tok)
    assert t.json()["Response"]["Response"]["IsPriceChanged"] is True and not STATE.bookings
    t2 = air(c, tok, "Ticket", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2),
             IsPriceChangeAccepted=True).json()
    assert t2["Response"]["Response"]["FlightItinerary"]["Status"] == "Ticketed"


def test_sim_price_move_detected_from_passenger_fares(c, tok):
    r = search(c, tok)
    res = pick(r, True)
    c.post("/sim/price-move", json={"key": res["_FlightKey"], "amount": 500})
    t = air(c, tok, "Ticket", TraceId=r["TraceId"], ResultIndex=res["ResultIndex"], Passengers=pax(2, res)).json()
    assert t["Response"]["Response"]["IsPriceChanged"] is True


def test_held_ticket_price_move(c, tok):
    r, _, b = hold(c, tok)
    fail(c, "Air.Ticket", "price_move", amount=1000)
    ids = {"PNR": b["Response"]["PNR"], "BookingId": b["Response"]["BookingId"]}
    t = air(c, tok, "Ticket", **ids).json()["Response"]["Response"]
    assert t["IsPriceChanged"] is True
    assert STATE.bookings[str(ids["BookingId"])]["Status"] == "Hold"


def test_ticket_sold_out(c, tok):
    fail(c, "Air.Ticket", "sold_out")
    _, _, t = lcc_ticket(c, tok)
    assert t.json()["Response"]["Error"]["ErrorCode"] == 11


def test_hold_expires_at_last_ticket_date(c, tok):
    _, res, b = hold(c, tok)
    c.post("/sim/clock", json={"set_to": res["LastTicketDate"]})
    c.post("/sim/clock", json={"advance_minutes": 5})
    tok = c.post("/SharedServices/SharedData.svc/rest/Authenticate",
                 json={"ClientId": "x", "UserName": "demo", "Password": "d", "EndUserIp": "1"}).json()["TokenId"]
    t = air(c, tok, "Ticket", PNR=b["Response"]["PNR"], BookingId=b["Response"]["BookingId"]).json()
    assert "not on hold" in t["Response"]["Error"]["ErrorMessage"]
    d = air(c, tok, "GetBookingDetails", BookingId=b["Response"]["BookingId"]).json()["Response"]
    assert d["FlightItinerary"]["Status"] == "Released"


# --- Air: details, release, charges, change requests ---------------------------------------------------

def test_get_booking_details_by_pnr_and_not_found(c, tok):
    _, _, b = hold(c, tok)
    d = air(c, tok, "GetBookingDetails", PNR=b["Response"]["PNR"]).json()["Response"]
    assert d["FlightItinerary"]["BookingId"] == b["Response"]["BookingId"]
    nf = air(c, tok, "GetBookingDetails", BookingId=999).json()["Response"]
    assert nf["ResponseStatus"] != 1 and nf["Error"]["ErrorCode"] == 13


def test_release_pnr(c, tok):
    _, res, b = hold(c, tok)
    key = res["_FlightKey"]
    assert STATE.seats_sold[key] == 2
    rel = air(c, tok, "ReleasePNRRequest", BookingId=b["Response"]["BookingId"], Source=4).json()["Response"]
    assert rel["ResponseStatus"] == 1 and rel["Status"] == "Released"
    assert STATE.seats_sold[key] == 0


def test_release_refuses_ticketed(c, tok):
    _, _, t = lcc_ticket(c, tok)
    bid = t.json()["Response"]["Response"]["BookingId"]
    rel = air(c, tok, "ReleasePNRRequest", BookingId=bid).json()["Response"]
    assert rel["ResponseStatus"] != 1


def test_release_error_switch(c, tok):
    _, _, b = hold(c, tok)
    fail(c, "Air.ReleasePNRRequest", "error")
    assert air(c, tok, "ReleasePNRRequest", BookingId=b["Response"]["BookingId"]).status_code == 500


def test_cancellation_charges_and_change_request(c, tok):
    _, _, t = lcc_ticket(c, tok, 2)
    it = t.json()["Response"]["Response"]["FlightItinerary"]
    bid = it["BookingId"]
    ch = air(c, tok, "GetCancellationCharges", BookingId=bid, RequestType=1).json()["Response"]
    assert ch["CancellationCharge"] == 2 * 3500
    paid = sum(p["Fare"]["PublishedFare"] for p in it["Passenger"])
    assert ch["RefundAmount"] == paid - 7000

    one = it["Passenger"][1]["Ticket"]["TicketId"]
    cr = air(c, tok, "SendChangeRequest", BookingId=bid, RequestType=2, CancellationType=3, TicketId=[one],
             Remarks="Guest dropped out").json()["Response"]
    assert len(cr["TicketCRInfo"]) == 1
    cr_id = cr["TicketCRInfo"][0]["ChangeRequestId"]
    st = air(c, tok, "GetChangeRequestStatus", ChangeRequestId=cr_id).json()["Response"]
    assert st["ChangeRequestStatus"] == 1 and st["RefundedAmount"] == 0
    dup = air(c, tok, "SendChangeRequest", BookingId=bid, RequestType=2, TicketId=[one]).json()["Response"]
    assert dup["ResponseStatus"] != 1

    c.post("/sim/clock", json={"advance_minutes": 31})
    st = air(c, tok, "GetChangeRequestStatus", ChangeRequestId=cr_id).json()["Response"]
    assert st["ChangeRequestStatus"] == 4 and st["CancellationCharge"] == 3500 and st["RefundedAmount"] > 0
    d = air(c, tok, "GetBookingDetails", BookingId=bid).json()["Response"]["FlightItinerary"]
    assert d["Status"] == "Ticketed" and d["Passenger"][1]["Ticket"]["Status"] == "Cancelled"


def test_full_cancel_and_reissue(c, tok):
    _, _, t = lcc_ticket(c, tok, 2)
    bid = t.json()["Response"]["Response"]["BookingId"]
    cr = air(c, tok, "SendChangeRequest", BookingId=bid, RequestType=1, CancellationType=3).json()["Response"]
    assert len(cr["TicketCRInfo"]) == 2
    c.post("/sim/clock", json={"advance_minutes": 31})
    d = air(c, tok, "GetBookingDetails", BookingId=bid).json()["Response"]["FlightItinerary"]
    assert d["Status"] == "Cancelled"

    _, _, t = lcc_ticket(c, tok, 1)
    bid = t.json()["Response"]["Response"]["BookingId"]
    cr = air(c, tok, "SendChangeRequest", BookingId=bid, RequestType=3).json()["Response"]
    c.post("/sim/clock", json={"advance_minutes": 120})
    st = air(c, tok, "GetChangeRequestStatus", ChangeRequestId=cr["TicketCRInfo"][0]["ChangeRequestId"]).json()
    assert st["Response"]["ChangeRequestStatus"] == 3  # still with the airline desk


def test_change_request_switches(c, tok):
    _, _, t = lcc_ticket(c, tok, 1)
    bid = t.json()["Response"]["Response"]["BookingId"]
    fail(c, "Air.SendChangeRequest", "error")
    assert air(c, tok, "SendChangeRequest", BookingId=bid, RequestType=1).status_code == 500
    fail(c, "Air.SendChangeRequest", "timeout_after_commit")
    assert air(c, tok, "SendChangeRequest", BookingId=bid, RequestType=1).status_code == 504
    assert len(STATE.change_requests) == 1


def test_airline_cancels_flight(c, tok):
    r, res_fsc, b = hold(c, tok)
    _, res_lcc, t = lcc_ticket(c, tok)
    lcc_it = t.json()["Response"]["Response"]["FlightItinerary"]
    out = c.post("/sim/cancel-flight", json={"airline": res_fsc["_FlightKey"][:2], "number": res_fsc["_FlightKey"][2:].split("@")[0],
                                             "date": "2027-01-14"}).json()
    assert out["affected_booking_ids"] == [b["Response"]["BookingId"]]
    held = air(c, tok, "GetBookingDetails", BookingId=b["Response"]["BookingId"]).json()["Response"]["FlightItinerary"]
    assert held["Status"] == "Released" and held["IsAirlineCancelled"]

    key = res_lcc["_FlightKey"]
    c.post("/sim/cancel-flight", json={"airline": key[:2], "number": key[2:].split("@")[0], "date": "2027-01-14"})
    it = air(c, tok, "GetBookingDetails", BookingId=lcc_it["BookingId"]).json()["Response"]["FlightItinerary"]
    assert it["Status"] == "Ticketed" and it["IsAirlineCancelled"]
    ch = air(c, tok, "GetCancellationCharges", BookingId=lcc_it["BookingId"], RequestType=1).json()["Response"]
    assert ch["CancellationCharge"] == 0
    assert all(x["_FlightKey"] != key for x in search(c, tok)["Results"][0])


# --- Hotel -----------------------------------------------------------------------------------------------

def hotel_offer(c, rooms=2, hotel="1000101", refundable=False):
    res = c.post(f"{HOTEL}/Search", json={
        "CheckIn": "2027-01-14", "CheckOut": "2027-01-16", "HotelCodes": hotel, "GuestNationality": "IN",
        "PaxRooms": [{"Adults": 2, "Children": 0, "ChildrenAges": []}] * rooms,
        "Filters": {"Refundable": refundable, "NoOfRooms": 0}}).json()
    return res["HotelResult"][0]["Rooms"][0]


def customers(n):
    return [{"CustomerNames": [{"Title": "Mr", "FirstName": f"G{i}", "LastName": "Rao", "Type": "Adult"}]}
            for i in range(n)]


def hotel_book(c, offer, rooms=2, ref="gp-ref-1", fare=None):
    return c.post(f"{HOTEL}/Book", json={
        "BookingCode": offer["BookingCode"], "CustomerDetails": customers(rooms), "ClientReferenceId": ref,
        "BookingReferenceId": ref, "TotalFare": offer["TotalFare"] if fare is None else fare,
        "EmailId": "x@example.com", "PhoneNumber": "9800000000", "BookingType": "Voucher", "PaymentMode": "Limit"})


def test_hotel_book_detail_cancel_free(c):
    offer = hotel_offer(c)
    b = hotel_book(c, offer).json()
    assert b["Status"]["Code"] == 200 and b["BookingStatus"] == "Confirmed"
    d = c.post(f"{HOTEL}/BookingDetail", json={"BookingReferenceId": "gp-ref-1"}).json()
    assert d["BookingDetail"]["ConfirmationNumber"] == b["ConfirmationNumber"]
    x = c.post(f"{HOTEL}/Cancel", json={"ConfirmationNumber": b["ConfirmationNumber"]}).json()
    assert x["CancellationCharge"] == 0 and x["RefundAmount"] == pytest.approx(offer["TotalFare"])
    again = c.post(f"{HOTEL}/Cancel", json={"ConfirmationNumber": b["ConfirmationNumber"]}).json()
    assert again["Status"]["Code"] != 200


def test_hotel_cancel_inside_deadline_charges_full(c):
    offer = hotel_offer(c)
    b = hotel_book(c, offer).json()
    c.post("/sim/clock", json={"set_to": "2027-01-10T00:00:00"})  # Sea Breeze is free until 7 days before
    x = c.post(f"{HOTEL}/Cancel", json={"ConfirmationNumber": b["ConfirmationNumber"]}).json()
    assert x["CancellationCharge"] == round(offer["TotalFare"]) and x["RefundAmount"] == pytest.approx(0, abs=1)


def test_hotel_non_refundable_charges_at_once(c):
    res = c.post(f"{HOTEL}/Search", json={
        "CheckIn": "2027-01-14", "CheckOut": "2027-01-16", "HotelCodes": "1000101", "GuestNationality": "IN",
        "PaxRooms": [{"Adults": 2}] * 2, "Filters": {"Refundable": False}}).json()
    nr = next(r for r in res["HotelResult"][0]["Rooms"] if not r["IsRefundable"])
    b = hotel_book(c, nr).json()
    x = c.post(f"{HOTEL}/Cancel", json={"ConfirmationNumber": b["ConfirmationNumber"]}).json()
    assert x["CancellationCharge"] == round(nr["TotalFare"])


def test_hotel_book_validation(c):
    offer = hotel_offer(c)
    assert hotel_book(c, offer, rooms=1).json()["Status"]["Code"] == 422
    assert c.post(f"{HOTEL}/Book", json={"BookingCode": "nope"}).json()["Status"]["Code"] == 422


def test_hotel_book_error_switch(c):
    offer = hotel_offer(c)
    fail(c, "Hotel.Book", "error")
    assert hotel_book(c, offer).status_code == 500 and not STATE.hotel_bookings


def test_hotel_book_timeout_after_commit_then_reconcile(c):
    offer = hotel_offer(c)
    fail(c, "Hotel.Book", "timeout_after_commit")
    assert hotel_book(c, offer, ref="gp-k1").status_code == 504
    d = c.post(f"{HOTEL}/BookingDetail", json={"BookingReferenceId": "gp-k1"}).json()
    assert d["Status"]["Code"] == 200 and d["BookingDetail"]["BookingStatus"] == "Confirmed"
    # no idempotency in TBO: a blind retry would book again
    assert hotel_book(c, offer, ref="gp-k1").json()["Status"]["Code"] == 200
    assert len(STATE.hotel_bookings) == 2


def test_hotel_book_price_move(c):
    offer = hotel_offer(c)
    fail(c, "Hotel.Book", "price_move", amount=1500)
    b = hotel_book(c, offer).json()
    assert b["Status"]["Code"] == 409 and b["TotalFare"] == pytest.approx(offer["TotalFare"] + 1500)
    assert not STATE.hotel_bookings
    c.post("/sim/price-move", json={"key": offer["BookingCode"], "amount": 800})
    assert hotel_book(c, offer).json()["Status"]["Code"] == 409
    assert hotel_book(c, offer, fare=offer["TotalFare"] + 800).json()["Status"]["Code"] == 200


def test_hotel_book_sold_out_switch_and_real(c):
    offer = hotel_offer(c)
    fail(c, "Hotel.Book", "sold_out")
    assert hotel_book(c, offer).json()["Status"]["Code"] == 410
    # Laguna Luxe has 12 rooms: book them all, then the next search finds nothing.
    big = hotel_offer(c, rooms=12, hotel="1000104")
    assert hotel_book(c, big, rooms=12, ref="all").json()["Status"]["Code"] == 200
    res = c.post(f"{HOTEL}/Search", json={"CheckIn": "2027-01-14", "CheckOut": "2027-01-16",
                                          "HotelCodes": "1000104", "PaxRooms": [{"Adults": 2}]}).json()
    assert res["Status"]["Code"] == 201
    assert c.post(f"{HOTEL}/PreBook", json={"BookingCode": big["BookingCode"]}).json()["Status"]["Code"] == 201


def test_hotel_cancel_switches(c):
    b = hotel_book(c, hotel_offer(c)).json()
    fail(c, "Hotel.Cancel", "error")
    assert c.post(f"{HOTEL}/Cancel", json={"ConfirmationNumber": b["ConfirmationNumber"]}).status_code == 500
    fail(c, "Hotel.Cancel", "timeout_after_commit")
    assert c.post(f"{HOTEL}/Cancel", json={"ConfirmationNumber": b["ConfirmationNumber"]}).status_code == 504
    d = c.post(f"{HOTEL}/BookingDetail", json={"ConfirmationNumber": b["ConfirmationNumber"]}).json()
    assert d["BookingDetail"]["BookingStatus"] == "Cancelled"


def test_hotel_booking_detail_not_found_and_error(c):
    assert c.post(f"{HOTEL}/BookingDetail", json={"BookingReferenceId": "nope"}).json()["Status"]["Code"] == 404
    fail(c, "Hotel.BookingDetail", "error")
    assert c.post(f"{HOTEL}/BookingDetail", json={"BookingReferenceId": "nope"}).status_code == 500


# --- Transfers -------------------------------------------------------------------------------------------

def transfer_book(c, ref="gp-tr-1", **extra):
    body = {"TransferCode": "GOI-TT12", "TransferDate": "2027-01-14", "PickUpTime": "13:30", "PaxCount": 20,
            "LeadPax": {"FirstName": "Asha", "LastName": "Iyer"}, "ClientReferenceId": ref, **extra}
    return c.post(f"{TR}/Book", json=body)


def test_transfer_book_detail_cancel(c):
    b = transfer_book(c, TotalFare=9000).json()
    assert b["Status"]["Code"] == 200 and b["TotalFare"] == 9000  # two 12-seat vehicles
    d = c.post(f"{TR}/BookingDetail", json={"ClientReferenceId": "gp-tr-1"}).json()
    assert d["BookingDetail"]["VehiclesBooked"] == 2
    x = c.post(f"{TR}/Cancel", json={"BookingId": b["BookingId"]}).json()
    assert x["CancellationCharge"] == 0


def test_transfer_cancel_late_charges(c):
    b = transfer_book(c).json()
    c.post("/sim/clock", json={"set_to": "2027-01-14T08:00:00"})
    x = c.post(f"{TR}/Cancel", json={"BookingId": b["BookingId"]}).json()
    assert x["CancellationCharge"] == 9000


def test_transfer_switches(c):
    fail(c, "Transfer.Book", "error")
    assert transfer_book(c).status_code == 500
    fail(c, "Transfer.Book", "sold_out")
    assert transfer_book(c).json()["Status"]["Code"] == 410
    fail(c, "Transfer.Book", "price_move", amount=500)
    assert transfer_book(c, TotalFare=9000).json()["Status"]["Code"] == 409
    fail(c, "Transfer.Book", "timeout_after_commit")
    assert transfer_book(c, ref="gp-tr-9").status_code == 504
    b = c.post(f"{TR}/BookingDetail", json={"ClientReferenceId": "gp-tr-9"}).json()["BookingDetail"]
    fail(c, "Transfer.Cancel", "error")
    assert c.post(f"{TR}/Cancel", json={"BookingId": b["BookingId"]}).status_code == 500
    assert STATE.transfer_bookings[b["BookingId"]]["BookingStatus"] == "Confirmed"


# --- Sim -------------------------------------------------------------------------------------------------

def test_sim_rejects_unknown_mode_and_lists_bookings(c, tok):
    assert c.post("/sim/fail-next", json={"endpoint": "Air.Book", "mode": "explode"}).json()["ok"] is False
    hold(c, tok)
    hotel_book(c, hotel_offer(c))
    out = c.get("/sim/bookings").json()
    assert len(out["air"]) == 1 and len(out["hotel"]) == 1
    assert c.get("/sim/state").json()["hotel_bookings"] == 1
