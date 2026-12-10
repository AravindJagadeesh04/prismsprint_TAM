import os

os.environ["TAM_DATA_MODE"] = "offline"

from fastapi.testclient import TestClient  # noqa: E402

from api import app  # noqa: E402

c = TestClient(app)


def test_catalogue_and_page():
    cat = c.get("/api/catalogue").json()
    assert cat["sectors"][0]["segments"]
    assert "TAM Sizer" in c.get("/").text
    assert c.get("/widget.js").status_code == 200


def test_size_and_override_changes_tam():
    base = c.post("/api/size", json={"sector": "janitorial_us", "mode": "offline"}).json()
    assert base["tam"]["base"] and base["tam"]["low"] < base["tam"]["base"] < base["tam"]["high"]
    edited = c.post("/api/size", json={"sector": "janitorial_us", "mode": "offline",
                                       "overrides": {"outsourced_share": 0.75}}).json()
    assert edited["tam"]["base"] > base["tam"]["base"]


def test_bad_sector_is_400_and_exports_work():
    assert c.post("/api/size", json={"sector": "nope"}).status_code == 400
    for fmt in ("html", "json", "csv"):
        assert c.post(f"/api/export/{fmt}", json={"sector": "janitorial_us", "mode": "offline"}).status_code == 200


CUSTOM = {"name": "Pest control", "naics": "561710", "geography": "United States", "segment": "Commercial", "currency": "USD",
          "inputs": {"market_revenue": {"value": 20e9}, "revenue_year": {"value": 2023}, "market_growth": {"value": 0.05},
                     "segment_share": {"value": 0.45}, "customers": {"value": 5e6}, "adoption_share": {"value": 0.3},
                     "annual_spend": {"value": 1500, "basis": "https://example.org/x"}}}


def test_industry_list_is_complete_and_flags_data_packs():
    d = c.get("/api/industries").json()
    assert len(d["industries"]) == 1012 and d["packs"]["561720"] == "janitorial_us"
    assert len(d["groups"]) == 96 and all(i["group"] in d["groups"] for i in d["industries"])
    assert d["groups"]["336"] == "Transportation Equipment Manufacturing"
    assert "aviation" in d["aliases"]


def test_manual_industry_sizes_and_is_labelled_user_entered():
    r = c.post("/api/size", json={"sector": "custom", "base_year": 2025, "currency": "USD", "custom": CUSTOM}).json()
    assert r["tam"]["base"] and all(i["origin"] == "user" for i in r["inputs"] if i["name"] != "base_year" and not i["group"])
    assert any("user-entered" in f["msg"] for f in r["flags"])
    assert next(i for i in r["inputs"] if i["name"] == "annual_spend")["source_url"].startswith("https://")


def test_manual_industry_rejects_missing_input():
    bad = {**CUSTOM, "inputs": {**CUSTOM["inputs"], "customers": {}}}
    assert c.post("/api/size", json={"sector": "custom", "custom": bad}).status_code == 400


def test_manual_industry_accepts_any_currency_code_and_lists_are_sorted():
    r = c.post("/api/size", json={"sector": "custom", "base_year": 2025, "currency": "QAR",
                                  "custom": {**CUSTOM, "currency": "QAR", "geography": "Qatar"}}).json()
    assert r["currency"] == "QAR" and "QAR" in r["tam"]["display"]["base"]
    cur = c.get("/api/catalogue").json()["currencies"]
    assert cur == sorted(cur) and "EUR" in cur


def test_geography_lists_cover_countries_and_regions():
    g = c.get("/api/catalogue").json()["geographies"]
    assert len(g["countries"]) > 200 and "India" in g["countries"] and "World" in g["regions"]
    assert g["countries"] == sorted(g["countries"]) and g["regions"] == sorted(g["regions"])


def test_funnel_sam_som_follow_the_shares_and_respond_to_edits():
    r = c.post("/api/size", json={"sector": "janitorial_us", "mode": "offline"}).json()
    f = r["funnel"]
    assert abs(f["sam"]["base"] - r["tam"]["base"] * f["sam_share"]) < 1
    assert f["som"]["base"] < f["sam"]["base"] < r["tam"]["base"]
    assert any("placeholder" in x["msg"] for x in r["flags"])
    e = c.post("/api/size", json={"sector": "janitorial_us", "mode": "offline", "overrides": {"win_rate": 0.4}}).json()
    assert e["funnel"]["som"]["base"] > f["som"]["base"] and e["funnel"]["sam"]["base"] == f["sam"]["base"]
