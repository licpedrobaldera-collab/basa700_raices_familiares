"""Búsqueda automática: revisa periódicamente a las personas fallecidas del árbol en WikiTree
y guarda coincidencias como candidatos elegibles (nunca modifica el árbol por sí sola)."""
import asyncio, hashlib, os, re, time, unicodedata
import httpx
from . import importer

def phon(s):
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower()
    for a, b in (("v", "b"), ("z", "s"), ("ll", "y"), ("ph", "f"), ("qu", "c"), ("k", "c"), ("ce", "se"), ("ci", "si"), ("ge", "je"), ("gi", "ji")):
        s = s.replace(a, b)
    s = re.sub(r"(?<!c)h", "", s)
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z ]", "", s)).strip()

def year(s):
    m = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", str(s or ""))
    return int(m.group(1)) if m else None

def score(p, m):
    if phon(p.get("apellidos")) != phon(m["apellidos"]): return None
    fp, fm = phon(p.get("nombres")).split(), phon(m["nombres"]).split()
    if not fp or not fm or fp[0] != fm[0]: return None
    yp, ym = year(p.get("nacF")), year(m["nacF"])
    if yp and ym: return "alta" if abs(yp - ym) <= 1 else None
    return "media" if (yp or ym) else "baja"

def cand(person_id, m, rel, conf, resumen=""):
    cid = "a" + hashlib.sha1((person_id + m["url"] + rel).encode()).hexdigest()[:14]
    return cid, {"id": cid, "estado": "elegible", "refId": person_id, "encontrado": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "origen": "automático",
                 "nombres": m["nombres"], "apellidos": m["apellidos"], "nacF": m["nacF"], "nacL": m["nacL"], "defF": m["defF"], "defL": m["defL"],
                 "pais": m["pais"], "lugar": m["nacL"], "relacion": rel, "confianza": conf, "resumen": resumen,
                 "fuentes": [{"titulo": "WikiTree " + m["url"].rsplit("/", 1)[-1], "url": m["url"]}], "fotos": []}

async def search_wikitree(p):
    params = {"action": "searchPerson", "FirstName": (p.get("nombres") or "").split()[0], "LastName": (p.get("apellidos") or "").split()[0], "fields": "*"}
    y = year(p.get("nacF"))
    if y: params["BirthDate"] = str(y)
    js = await importer.wt_get(params)
    return [importer.wt_person(d) for d in importer._wt_people(js)]

async def parents_of(m):
    js = await importer.wt_get({"action": "getAncestors", "key": m["url"].rsplit("/", 1)[-1], "depth": 2, "fields": "*"})
    by = {x["wid"]: x for x in (importer.wt_person(d) for d in importer._wt_people(js))}
    return by.get(m["padre_w"]), by.get(m["madre_w"])

async def run_once(store, limit=5):
    state = store.get("auto", "state") or {"checked": {}}
    people = [x["data"] | {"id": x["id"]} for x in store.list("people")]
    elig = [p for p in people if not p.get("vivo") and (p.get("nombres") or "").strip() and (p.get("apellidos") or "").strip()
            and not str(p.get("nombres")).startswith("Nuevo")]
    elig.sort(key=lambda p: state["checked"].get(p["id"], 0))
    st = {"revisadas": 0, "candidatos": 0}
    for p in elig[:limit]:
        state["checked"][p["id"]] = int(time.time()); st["revisadas"] += 1
        try:
            found = await search_wikitree(p)
        except (importer.UserError, httpx.HTTPError, ValueError) as e:
            st["error"] = str(e) or "No se pudo consultar WikiTree"; continue
        for m in found:
            if m["living"] or not m["wid"]: continue
            conf = score(p, m)
            if not conf: continue
            cid, c = cand(p["id"], m, "misma persona", conf, "Perfil público de WikiTree con el mismo nombre y año de nacimiento.")
            if store.get("candidatos", cid) is None:
                store.put("candidatos", cid, c); st["candidatos"] += 1
            if conf == "alta":
                try:
                    pa, ma = await parents_of(m)
                except (importer.UserError, httpx.HTTPError, ValueError):
                    continue
                for rel, x, have in (("padre", pa, p.get("padre")), ("madre", ma, p.get("madre"))):
                    if x and not have and not x["living"]:
                        pid, pc = cand(p["id"], x, rel, "media", f"{rel.capitalize()} de {m['nombres']} {m['apellidos']} según WikiTree.")
                        if store.get("candidatos", pid) is None:
                            store.put("candidatos", pid, pc); st["candidatos"] += 1
    state["last_run"] = int(time.time()); state["last"] = st
    store.put("auto", "state", state)
    return st

def status(store):
    s = store.get("auto", "state") or {}
    hrs = float(os.getenv("AUTO_ENRICH_HOURS", "24"))
    return {"enabled": hrs > 0, "every_hours": hrs, "last_run": s.get("last_run"), "last": s.get("last")}

async def loop(get_store):
    hrs = float(os.getenv("AUTO_ENRICH_HOURS", "24"))
    if hrs <= 0: return
    await asyncio.sleep(90)
    while True:
        try:
            st = get_store()
            last = (st.get("auto", "state") or {}).get("last_run") or 0
            if time.time() - last >= hrs * 3600:
                await run_once(st, limit=int(os.getenv("AUTO_ENRICH_BATCH", "8")))
        except Exception:
            pass
        await asyncio.sleep(1800)

async def keepalive():
    url = os.getenv("RENDER_EXTERNAL_URL") or os.getenv("PUBLIC_URL")
    if not url: return
    while True:
        await asyncio.sleep(600)
        try:
            async with httpx.AsyncClient(timeout=30) as c: await c.get(url.rstrip("/") + "/api/health")
        except Exception:
            pass
