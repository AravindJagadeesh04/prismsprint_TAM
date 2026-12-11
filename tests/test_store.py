import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import api  # noqa: E402
from tam import store  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "SAVE_DIR", tmp_path / "saved")
    return TestClient(api.app)


BODY = {"mode": "tri", "scope": {"sector": "janitorial_us"}, "context": "offices",
        "request": {"sector": "janitorial_us", "mode": "offline", "overrides": {"outsourced_share": 0.7}},
        "findings": {"outsourced_share": {"label": "x", "value": 0.7, "quote": "q", "url": "https://example.org"}}}


def test_save_list_open_resave_delete(client):
    m = client.post("/api/saves", json=BODY).json()
    assert m["edited"] == 1 and m["researched"] == 1 and m["tam"]["base"].startswith("USD")
    assert [x["id"] for x in client.get("/api/saves").json()] == [m["id"]]
    rec = client.get(f"/api/saves/{m['id']}").json()
    assert rec["overrides"] == {"outsourced_share": 0.7} and rec["findings"]["outsourced_share"]["quote"] == "q"
    again = client.post("/api/saves", json={**BODY, "id": m["id"], "title": "Renamed"}).json()
    assert again["id"] == m["id"] and again["title"] == "Renamed" and again["created"] == m["created"]
    assert len(client.get("/api/saves").json()) == 1
    assert client.get(f"/api/saves/{m['id']}/report").status_code == 200
    assert client.delete(f"/api/saves/{m['id']}").status_code == 200
    assert client.get("/api/saves").json() == [] and client.get(f"/api/saves/{m['id']}").status_code == 404


def test_ids_cannot_escape_the_folder(client):
    assert client.get("/api/saves/..%2F..%2Fsecret").status_code == 404
    assert client.delete("/api/saves/..%2Fx").status_code in (404, 405)
    with pytest.raises(store.StoreError):
        store.load("../etc/passwd")


def test_damaged_files_are_skipped_not_fatal(client):
    (store.SAVE_DIR).mkdir(parents=True, exist_ok=True)
    (store.SAVE_DIR / "broken.json").write_text("{not json", encoding="utf-8")
    assert client.get("/api/saves").json() == []
