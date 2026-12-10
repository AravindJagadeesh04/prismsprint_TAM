import os

os.environ["TAM_DATA_MODE"] = "offline"

from fastapi.testclient import TestClient  # noqa: E402

from api import app  # noqa: E402

c = TestClient(app)


def test_catalogue_and_page():
    cat = c.get("/api/catalogue").json()
    assert cat["sectors"][0]["segments"]
    assert "Prism TAM Sizer" in c.get("/").text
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
