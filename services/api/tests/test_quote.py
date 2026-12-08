from __future__ import annotations

from grouppilot.contracts.tools import BuildQuoteIn, QuoteItem
from grouppilot.copilot import service
from grouppilot.core import models as m
from grouppilot.tools import quote as q
from grouppilot.tools.quote import payer_for

TRIP = {"payer_preset": "sponsor_topup", "sponsor_payer_id": "company"}


def test_payer_rules():
    hh = {"payer_id": "hh_wallet", "billed_to": None}
    assert payer_for({}, hh, TRIP, is_topup=False) == "company"
    assert payer_for({}, hh, TRIP, is_topup=True) == "hh_wallet"
    assert payer_for({"pays_own": True}, hh, TRIP, is_topup=False) == "hh_wallet"
    assert payer_for({}, {"payer_id": None, "billed_to": "host_b"}, {**TRIP, "payer_preset": "one_payer"}, False) == "host_b"
    assert payer_for({}, hh, {**TRIP, "payer_preset": "each_pays_own"}, False) == "hh_wallet"
    assert payer_for({}, {}, {"payer_preset": "one_payer"}, False) == "unassigned"


def test_scripted_quote_covers_everyone(session):
    out = service.chat(session, "trp_zenith_goa", "Plan the Goa offsite from the brief")
    assert out["mode"] == "scripted"
    tools = [st["tool"] for st in out["steps"]]
    assert tools[0] == "get_trip" and tools[-1] == "build_quote"
    assert tools.count("search_flights") == 6  # out and back from three cities
    assert all(st["ok"] for st in out["steps"])
    row = session.query(m.Quote).filter_by(trip_id="trp_zenith_goa", status="draft").one()
    data = row.data
    covered = {t for ln in data["lines"] for t in ln["travellers"]}
    assert len(covered) == 28
    assert sum(ln["amount_paise"] for ln in data["lines"]) == data["total_paise"]
    assert sum(b["amount_paise"] for b in data["by_payer"]) == data["total_paise"]
    payers = {b["payer_id"] for b in data["by_payer"]}
    assert "zg_pay_company" in payers
    assert len(payers) == 3  # the company and the two spouses' households
    assert not any("don't have" in w for w in data["warnings"])
    assert "Quote ready" in out["reply"]


def test_markup_and_topup(session):
    service.chat(session, "trp_zenith_goa", "plan it")
    opts = {o.option_id: o for o in session.query(m.SearchOption).filter_by(trip_id="trp_zenith_goa")}
    hotel = next(k for k, o in opts.items() if o.product == "hotel")
    flight = next(k for k, o in opts.items() if o.product == "air" and o.data["origin"] == "BOM")
    t1 = session.query(m.Traveller).filter_by(trip_id="trp_zenith_goa", origin="BOM").first()
    quote, view = q.build(session, BuildQuoteIn(trip_id="trp_zenith_goa", markup_pct=10, items=[
        QuoteItem(option_id=flight, travellers="origin:BOM"),
        QuoteItem(option_id=hotel, travellers=t1.id, is_topup=True),
    ]))
    assert quote.markup_paise == quote.total_paise - quote.supplier_total_paise
    assert abs(quote.total_paise - round(quote.supplier_total_paise * 1.1)) <= len(quote.lines)
    topup = [ln for ln in quote.lines if ln.is_topup]
    assert topup and topup[0].payer_id != "zg_pay_company"
    assert any("don't have a hotel" in w for w in quote.warnings)


def test_wedding_hosts_split(session):
    service.chat(session, "trp_udaipur_wedding", "Plan the wedding travel")
    row = session.query(m.Quote).filter_by(trip_id="trp_udaipur_wedding", status="draft").one()
    payers = {b["payer_id"] for b in row.data["by_payer"]}
    assert {"uw_pay_sharma", "uw_pay_mehta"} <= payers
    assert "unassigned" not in payers


def test_transfer_options_keep_supplier_code(session):
    service.chat(session, "trp_zenith_goa", "plan it")
    t = session.query(m.SearchOption).filter_by(trip_id="trp_zenith_goa", product="transfer").first()
    assert t.data["ref"]["raw"]["transfer_code"].startswith("GOI-")
