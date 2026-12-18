import os, tempfile
import pytest
from fastapi.testclient import TestClient

@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("APP_PASSWORD", "editar123")
    monkeypatch.setenv("VIEW_PASSWORD", "leer123")
    monkeypatch.setenv("SECRET_KEY", "x" * 32)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from server import main
    main._store = None
    main._fails.clear()
    return TestClient(main.app)

def login(c, pw):
    r = c.post("/api/login", json={"password": pw})
    return r

def test_requires_login(client):
    assert client.get("/api/db/people").status_code == 401
    assert client.get("/api/config").json()["role"] is None

def test_bad_password_and_throttle(client):
    for _ in range(5):
        assert login(client, "mal").status_code == 401
    assert login(client, "editar123").status_code == 429

def test_edit_roundtrip(client):
    r = login(client, "editar123"); assert r.status_code == 200 and r.json()["role"] == "edit"
    assert client.put("/api/db/people/p1", json={"id": "p1", "nombres": "Ana"}).status_code == 200
    assert client.get("/api/db/people/p1").json()["data"]["nombres"] == "Ana"
    assert client.patch("/api/db/people/p1", json={"apellidos": "Díaz"}).status_code == 200
    docs = client.get("/api/db/people").json()["docs"]
    assert docs == [{"id": "p1", "data": {"id": "p1", "nombres": "Ana", "apellidos": "Díaz"}}]
    assert client.delete("/api/db/people/p1").status_code == 200
    assert client.get("/api/db/people/p1").status_code == 404

def test_view_role_is_read_only(client):
    login(client, "editar123"); client.put("/api/db/trees/t", json={"nombre": "X"}); client.cookies.clear()
    assert login(client, "leer123").json()["role"] == "view"
    assert client.get("/api/db/trees").status_code == 200
    assert client.put("/api/db/trees/t2", json={"a": 1}).status_code == 403
    assert client.post("/api/assets", content=b"x", headers={"content-type": "image/png"}).status_code == 403

def test_bearer_token(client):
    tok = login(client, "editar123").json()["token"]; client.cookies.clear()
    assert client.get("/api/db/people", headers={"Authorization": "Bearer " + tok}).status_code == 200
    assert client.get("/api/db/people", headers={"Authorization": "Bearer " + tok[:-2] + "00"}).status_code == 401

def test_validation(client):
    login(client, "editar123")
    assert client.get("/api/db/otra").status_code == 404
    assert client.put("/api/db/people/a%20b", json={}).status_code in (400, 404)
    assert client.put("/api/db/people/x", content=b"[1]").status_code == 400
    assert client.put("/api/db/people/x", content=b"x" * 1_100_000).status_code == 413

def test_assets(client):
    login(client, "editar123")
    png = b"\x89PNG\r\n\x1a\nabc"
    r = client.post("/api/assets", content=png, headers={"content-type": "image/png", "x-filename": "acta%20uno.png"})
    assert r.status_code == 200
    j = r.json(); assert j["url"].startswith("/_blob/")
    g = client.get(j["url"]); assert g.status_code == 200 and g.content == png and g.headers["content-type"] == "image/png"
    assert client.post("/api/assets", content=b"MZ", headers={"content-type": "application/x-msdownload"}).status_code == 415
    client.cookies.clear(); assert client.get(j["url"]).status_code == 401

def test_export_and_ai_off(client):
    login(client, "editar123"); client.put("/api/db/people/a", json={"n": 1})
    assert client.get("/api/export").json()["datos"]["people"]["a"] == {"n": 1}
    assert client.get("/api/config").json()["ai"] is False
    assert client.post("/api/ai", json={"messages": []}).status_code == 404

def test_health_and_static(client):
    assert client.get("/api/health").json() == {"ok": True}
    r = client.get("/"); assert r.status_code == 200 and "Raíces Familiares" in r.text
    assert client.get("/manifest.webmanifest").status_code == 200 and client.get("/sw.js").status_code == 200
    assert "frame-ancestors" in r.headers["content-security-policy"]
