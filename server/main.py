import asyncio, base64, hashlib, hmac, json, os, re, secrets, time, uuid
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from . import ai, auto, importer
from .store import Store

WEB = Path(__file__).resolve().parent.parent / "web"
COLS = {"people", "trees", "candidatos", "historial"}
ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
MAX_DOC = 1_000_000
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_MB", "32")) * 1024 * 1024
ALLOWED_TYPES = ("image/", "video/mp4", "video/webm", "application/pdf", "text/plain", "text/csv")
TTL = 60 * 60 * 24 * 30

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(_):
    if os.getenv("RENDER") and not os.getenv("APP_PASSWORD"):
        raise RuntimeError("Falta APP_PASSWORD: sin contraseña, cualquiera podría ver y editar su árbol.")
    store()
    tasks = [asyncio.create_task(auto.loop(store)), asyncio.create_task(auto.keepalive())]
    yield
    for t in tasks:
        t.cancel()

app = FastAPI(title="Raíces Familiares", docs_url=None, redoc_url=None, lifespan=lifespan)
_store = None
_fails = {}

def store():
    global _store
    if _store is None:
        _store = Store()
    return _store

def secret():
    k = os.getenv("SECRET_KEY")
    if not k:
        k = hashlib.sha256((os.getenv("APP_PASSWORD", "") + "dev").encode()).hexdigest()
    return k.encode()

def auth_on():
    return bool(os.getenv("APP_PASSWORD") or os.getenv("VIEW_PASSWORD"))

def sign(role, exp):
    msg = f"{role}.{exp}"
    return msg + "." + hmac.new(secret(), msg.encode(), hashlib.sha256).hexdigest()

def verify(tok):
    try:
        role, exp, sig = tok.split(".")
        good = hmac.new(secret(), f"{role}.{exp}".encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, good) and int(exp) > time.time() and role in ("edit", "view"):
            return role
    except Exception:
        pass
    return None

def role_of(request: Request):
    if not auth_on():
        return "edit"
    tok = request.cookies.get("rf_session") or ""
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        tok = h[7:].strip()
    return verify(tok)

def need_read(request: Request):
    r = role_of(request)
    if not r:
        raise HTTPException(401, "No autenticado")
    return r

def need_edit(request: Request):
    r = need_read(request)
    if r != "edit":
        raise HTTPException(403, "Solo lectura")
    return r

@app.middleware("http")
async def headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    ancestors = os.getenv("FRAME_ANCESTORS", "'self'")
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
        f"style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors {ancestors}")
    return resp

@app.get("/api/health")
def health():
    store().list("trees")
    return {"ok": True}

@app.get("/api/config")
def config(request: Request):
    return {"auth": auth_on(), "role": role_of(request), "ai": ai.enabled(), "storage": "s3" if store().s3 else "db"}

@app.post("/api/login")
async def login(request: Request, response: Response):
    ip = request.client.host if request.client else "?"
    now = time.time()
    fails = [t for t in _fails.get(ip, []) if now - t < 60]
    if len(fails) >= 5:
        raise HTTPException(429, "Demasiados intentos")
    body = await request.json()
    pw = str(body.get("password", ""))
    role = None
    edit, view = os.getenv("APP_PASSWORD", ""), os.getenv("VIEW_PASSWORD", "")
    if edit and hmac.compare_digest(pw.encode(), edit.encode()):
        role = "edit"
    elif view and hmac.compare_digest(pw.encode(), view.encode()):
        role = "view"
    if not role:
        _fails[ip] = fails + [now]
        raise HTTPException(401, "Contraseña incorrecta")
    tok = sign(role, int(now) + TTL)
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie("rf_session", tok, max_age=TTL, httponly=True, secure=secure, samesite="none" if secure else "lax")
    return {"role": role, "token": tok}

@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("rf_session")
    return {"ok": True}

def col_ok(col):
    if col not in COLS:
        raise HTTPException(404, "Colección desconocida")

def id_ok(id):
    if not ID_RE.match(id):
        raise HTTPException(400, "Identificador no válido")

async def json_body(request: Request):
    raw = await request.body()
    if len(raw) > MAX_DOC:
        raise HTTPException(413, "Documento demasiado grande")
    try:
        d = json.loads(raw)
    except Exception:
        raise HTTPException(400, "JSON no válido")
    if not isinstance(d, dict):
        raise HTTPException(400, "Se esperaba un objeto")
    return d

@app.get("/api/db/{col}")
def list_docs(col: str, _=Depends(need_read)):
    col_ok(col)
    return {"docs": store().list(col)}

@app.get("/api/db/{col}/{id}")
def get_doc(col: str, id: str, _=Depends(need_read)):
    col_ok(col); id_ok(id)
    d = store().get(col, id)
    if d is None:
        raise HTTPException(404, "No existe")
    return {"id": id, "data": d}

@app.put("/api/db/{col}/{id}")
async def put_doc(col: str, id: str, request: Request, _=Depends(need_edit)):
    col_ok(col); id_ok(id)
    store().put(col, id, await json_body(request))
    return {"ok": True}

@app.patch("/api/db/{col}/{id}")
async def patch_doc(col: str, id: str, request: Request, _=Depends(need_edit)):
    col_ok(col); id_ok(id)
    if not store().merge(col, id, await json_body(request)):
        raise HTTPException(404, "No existe")
    return {"ok": True}

@app.delete("/api/db/{col}/{id}")
def del_doc(col: str, id: str, _=Depends(need_edit)):
    col_ok(col); id_ok(id)
    store().remove(col, id)
    return {"ok": True}

@app.post("/api/assets")
async def upload(request: Request, _=Depends(need_edit)):
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if not any(ctype.startswith(t) for t in ALLOWED_TYPES):
        raise HTTPException(415, "Tipo de archivo no permitido")
    if int(request.headers.get("content-length") or 0) > MAX_UPLOAD:
        raise HTTPException(413, "Archivo demasiado grande")
    blob = await request.body()
    if len(blob) > MAX_UPLOAD:
        raise HTTPException(413, "Archivo demasiado grande")
    id = uuid.uuid4().hex
    from urllib.parse import unquote
    store().put_asset(id, ctype, unquote(request.headers.get("x-filename", ""))[:200], blob)
    return {"id": id, "url": "/_blob/" + id, "sizeBytes": len(blob), "contentType": ctype}

@app.get("/_blob/{id}")
def blob(id: str, _=Depends(need_read)):
    id_ok(id)
    a = store().get_asset(id)
    if not a:
        raise HTTPException(404, "No existe")
    ctype, data = a
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=31536000, immutable", "Content-Disposition": "inline",
                                                    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})

@app.post("/api/ai")
async def ai_ask(request: Request, _=Depends(need_edit)):
    if not ai.enabled():
        raise HTTPException(404, "IA no configurada")
    b = await json_body(request)
    try:
        text, sources = await ai.ask(b.get("messages") or [], b.get("images") or [], bool(b.get("webSearch")))
    except Exception as e:
        raise HTTPException(502, str(e))
    return {"text": text, "sources": sources}

@app.get("/api/export")
def export(_=Depends(need_edit)):
    return JSONResponse({"raices": 3, "exportado": int(time.time()), "datos": store().export()})

@app.post("/api/import/url")
async def import_url(request: Request, _=Depends(need_edit)):
    b = await json_body(request)
    try:
        return await importer.import_url(str(b.get("url", "")))
    except importer.UserError as e:
        raise HTTPException(422, str(e))

@app.get("/api/auto/status")
def auto_status(_=Depends(need_read)):
    return auto.status(store())

@app.post("/api/auto/run")
async def auto_run(_=Depends(need_edit)):
    return await auto.run_once(store(), limit=5)

app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
