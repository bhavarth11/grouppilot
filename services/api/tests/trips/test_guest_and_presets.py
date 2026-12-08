"""Guest links, mock payment and who-pays presets, through the API."""

from __future__ import annotations

ZG, UW = "trp_zenith_goa", "trp_udaipur_wedding"


def plan(api, trip):
    r = api.post(f"/trips/{trip}/copilot", json={"text": "Plan this from the brief"})
    assert r.status_code == 200
    return api.get(f"/trips/{trip}/quote").json()


def link(api, trip, name):
    rows = api.get(f"/trips/{trip}/guest-links").json()
    return next(r for r in rows if r["name"] == name)


def test_links_before_and_after_a_quote(api):
    rows = api.get(f"/trips/{UW}/guest-links").json()
    # Two hosts, then 14 households.
    assert [r["kind"] for r in rows] == ["payer"] * 2 + ["household"] * 14
    assert all(len(r["token"]) == 24 and r["owed_paise"] == 0 for r in rows)
    plan(api, UW)
    khanna = link(api, UW, "Friends: Khanna")
    assert khanna["owed_paise"] > 0 and khanna["paid_paise"] == 0
    assert api.get("/guest/not-a-real-token").status_code == 404


def test_guest_view_shows_own_lines_and_who_covers_the_rest(api):
    plan(api, UW)
    friends = api.get(link(api, UW, "Friends: Khanna")["path"]).json()
    assert friends["payer"] == "Khanna household" and friends["travellers"]
    assert friends["lines"] and friends["owed_paise"] == sum(x["amount_paise"] for x in friends["lines"])
    assert friends["due_paise"] == friends["owed_paise"] and friends["covered_by"] == []
    family = api.get(link(api, UW, "Sharma grandparents")["path"]).json()
    assert family["payer"] is None and family["owed_paise"] == 0 and family["lines"] == []
    assert [c["payer"] for c in family["covered_by"]] == ["Sharma family (host)"]
    assert {t["notes"] for t in family["travellers"]} >= {"Senior, ground-floor room"}
    host = api.get(link(api, UW, "Sharma family (host)")["path"]).json()
    quote = api.get(f"/trips/{UW}/quote").json()
    sharma = next(b["amount_paise"] for b in quote["by_payer"] if b["payer_id"] == "uw_pay_sharma")
    assert host["kind"] == "payer" and host["owed_paise"] == sharma


def test_mock_payment(api):
    plan(api, UW)
    path = link(api, UW, "Friends: Khanna")["path"]
    view = api.get(path).json()
    part = api.post(f"{path}/pay", json={"amount_paise": 100000}).json()
    assert part["paid_paise"] == 100000 and part["due_paise"] == view["owed_paise"] - 100000
    assert api.post(f"{path}/pay", json={"amount_paise": view["owed_paise"]}).status_code == 409
    done = api.post(f"{path}/pay").json()
    assert done["due_paise"] == 0 and done["paid_paise"] == view["owed_paise"]
    assert api.post(f"{path}/pay").status_code == 409
    assert link(api, UW, "Friends: Khanna")["paid_paise"] == view["owed_paise"]
    grandparents = link(api, UW, "Sharma grandparents")["path"]
    assert api.post(f"{grandparents}/pay").status_code == 409


def test_switching_presets_reprices_the_same_items(api):
    before = plan(api, ZG)
    assert api.get(f"/trips/{ZG}").json()["version"] == 1
    payers = lambda q: {b["payer_name"]: b["amount_paise"] for b in q["by_payer"]}  # noqa: E731
    assert payers(before)["Zenith Pharma Ltd"] > 0

    r = api.put(f"/trips/{ZG}/payer-preset", json={"payer_preset": "each_pays_own"}).json()
    own = r["quote"]
    assert r["payer_preset"] == "each_pays_own" and "Zenith Pharma Ltd" not in payers(own)
    assert own["supplier_total_paise"] == before["supplier_total_paise"]
    assert {ln["option_id"] for ln in own["lines"]} == {ln["option_id"] for ln in before["lines"]}
    assert api.get(f"/trips/{ZG}").json()["version"] == 2
    assert api.get(f"/trips/{ZG}/quote").json()["id"] == own["id"]

    one = api.put(f"/trips/{ZG}/payer-preset", json={"payer_preset": "one_payer"}).json()["quote"]
    # One payer covers everyone except the two spouses marked pays_own, who always pay their own share.
    assert set(payers(one)) == {"Zenith Pharma Ltd", "Neha Sharma", "Rohan Kulkarni"}
    assert api.put(f"/trips/{ZG}/payer-preset", json={"payer_preset": "nobody"}).status_code == 422
    assert [p["id"] for p in api.get("/payer-presets").json()] == ["one_payer", "each_pays_own", "sponsor_topup"]


def test_preset_without_a_quote(api):
    r = api.put(f"/trips/{UW}/payer-preset", json={"payer_preset": "each_pays_own"})
    assert r.status_code == 200 and r.json()["quote"] is None
