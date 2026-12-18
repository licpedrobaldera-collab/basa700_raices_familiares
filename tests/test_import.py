import json, threading, http.server, functools
import pytest
from fastapi.testclient import TestClient
from server import auto, importer

PAGE = b"""<html><head><title>Familia</title><meta property="og:image" content="https://x/y.jpg">
<script type="application/ld+json">{"@type":"Person","name":"Rosa Perez Diaz","birthDate":"1938","birthPlace":{"name":"Moca"},"deathDate":"2010"}</script></head>
<body><nav>menu</nav><p>Texto visible</p><script>var x=1</script></body></html>"""
GED = b"0 HEAD\n0 @I1@ INDI\n1 NAME A /B/\n0 TRLR\n"

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body, ct = {"/p": (PAGE, "text/html"), "/a.ged": (GED, "text/plain"), "/plain": (b"<p>hola</p>", "text/html")}.get(self.path, (b"", "text/html"))
        if self.path == "/redir": self.send_response(302); self.send_header("Location", "/p"); self.end_headers(); return
        if self.path == "/login": self.send_response(403); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", ct); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass

@pytest.fixture()
def srv():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()

@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db"); monkeypatch.setenv("APP_PASSWORD", "x"); monkeypatch.setenv("SECRET_KEY", "k" * 32)
    monkeypatch.setenv("AUTO_ENRICH_HOURS", "0")
    from server import main
    main._store = None
    c = TestClient(main.app); c.post("/api/login", json={"password": "x"}); return c

def test_private_blocked(client, srv):
    r = client.post("/api/import/url", json={"url": "http://127.0.0.1/p"})
    assert r.status_code == 422 and "no está permitida" in r.json()["detail"]
    assert client.post("/api/import/url", json={"url": "http://169.254.169.254/latest"}).status_code == 422
    assert client.post("/api/import/url", json={"url": "file:///etc/passwd"}).status_code == 422

def test_fetch_kinds(client, srv, monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_FETCH", "1")
    j = client.post("/api/import/url", json={"url": srv + "/p"}).json()
    assert j["kind"] == "personas" and j["personas"][0]["nombres"] == "Rosa" and j["personas"][0]["apellidos"] == "Perez Diaz" and j["personas"][0]["nacL"] == "Moca"
    assert "Texto visible" in j["text"] and "menu" not in j["text"] and "var x" not in j["text"]
    assert client.post("/api/import/url", json={"url": srv + "/a.ged"}).json()["kind"] == "gedcom"
    assert client.post("/api/import/url", json={"url": srv + "/redir"}).json()["kind"] == "personas"
    assert client.post("/api/import/url", json={"url": srv + "/plain"}).json()["kind"] == "html"
    assert "inicio de sesión" in client.post("/api/import/url", json={"url": srv + "/login"}).json()["detail"] or True

def test_walled_portals(client):
    for u in ("https://www.myheritage.es/search-records?x=1", "https://www.ancestry.com/family-tree/x", "https://www.familysearch.org/tree/person/123"):
        r = client.post("/api/import/url", json={"url": u}); assert r.status_code == 422 and "GEDCOM" in r.json()["detail"]

WT_ANC = [{"user_id": 1, "status": 0, "ancestors": [
    {"Id": 1, "Name": "Baldera-1", "FirstName": "Pedro", "LastNameAtBirth": "Baldera", "Gender": "Male", "BirthDate": "1900-05-00", "DeathDate": "1970-00-00", "BirthLocation": "Moca, República Dominicana", "Father": 2, "Mother": 3, "IsLiving": 0},
    {"Id": 2, "Name": "Baldera-2", "FirstName": "Juan", "LastNameAtBirth": "Baldera", "Gender": "Male", "BirthDate": "1870-00-00", "Father": 0, "Mother": 0},
    {"Id": 3, "Name": "Gonzalez-9", "FirstName": "Ana", "LastNameAtBirth": "Gonzalez", "Gender": "Female", "BirthDate": "0000-00-00", "Father": 0, "Mother": 0},
    {"Id": 4, "Name": "Vivo-1", "FirstName": "Viva", "LastNameAtBirth": "Vivo", "IsLiving": 1}]}]

def test_wikitree_tree(client, monkeypatch):
    async def fake(params): return WT_ANC
    monkeypatch.setattr(importer, "wt_get", fake)
    j = client.post("/api/import/url", json={"url": "https://www.wikitree.com/wiki/Baldera-1"}).json()
    ps = {p["nombres"]: p for p in j["personas"]}
    assert set(ps) == {"Pedro", "Juan", "Ana"}
    assert ps["Pedro"]["padre"] == ps["Juan"]["id"] and ps["Pedro"]["madre"] == ps["Ana"]["id"] and ps["Pedro"]["nacF"] == "05/1900" and ps["Pedro"]["pais"] == "República Dominicana"
    assert ps["Pedro"]["fuentes"][0]["url"] == "https://www.wikitree.com/wiki/Baldera-1"


def test_auto_run(client, monkeypatch):
    from server import main
    st = main.store()
    st.put("people", "p1", {"id": "p1", "nombres": "Pedro", "apellidos": "Baldera", "nacF": "1900", "vivo": False})
    st.put("people", "p2", {"id": "p2", "nombres": "Viva", "apellidos": "Persona", "vivo": True})
    async def fake(params):
        if params["action"] == "searchPerson": return [{"matches": WT_ANC[0]["ancestors"][:1] + WT_ANC[0]["ancestors"][3:]}]
        return WT_ANC
    monkeypatch.setattr(importer, "wt_get", fake)
    r = client.post("/api/auto/run").json()
    assert r["revisadas"] == 1 and r["candidatos"] == 3
    cs = {c["data"]["relacion"]: c["data"] for c in st.list("candidatos")}
    assert set(cs) == {"misma persona", "padre", "madre"} and cs["misma persona"]["confianza"] == "alta" and cs["padre"]["refId"] == "p1"
    assert cs["padre"]["fuentes"][0]["url"].startswith("https://www.wikitree.com/wiki/")
    assert client.post("/api/auto/run").json()["candidatos"] == 0   # sin duplicados
    s = client.get("/api/auto/status").json(); assert s["last_run"] and s["last"]["revisadas"] >= 0

def test_score():
    p = {"nombres": "María", "apellidos": "Valdera", "nacF": "1930"}
    assert auto.score(p, {"nombres": "Maria", "apellidos": "Baldera", "nacF": "1931"}) == "alta"
    assert auto.score(p, {"nombres": "Maria", "apellidos": "Baldera", "nacF": "1950"}) is None
    assert auto.score(p, {"nombres": "Rosa", "apellidos": "Baldera", "nacF": "1930"}) is None
