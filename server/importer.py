"""Importar desde un enlace: GEDCOM, páginas públicas con datos estructurados y WikiTree (API pública)."""
import ipaddress, json, os, re, socket, uuid
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
import httpx

UA = "RaicesFamiliares/1.0 (+https://github.com; genealogia familiar)"
MAX_BYTES = 3 * 1024 * 1024
WALLED = ("myheritage.", "ancestry.", "23andme.", "geni.com", "familysearch.org", "findmypast.", "mocavo.", "facebook.com", "instagram.com")
WT_API = "https://api.wikitree.com/api.php"

class UserError(Exception):
    """Error que se muestra tal cual al usuario."""

def _allow_private():
    return bool(os.getenv("ALLOW_PRIVATE_FETCH"))

def _resolve(host):
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        raise UserError("No se pudo encontrar esa dirección.")
    ips = [ipaddress.ip_address(i[4][0]) for i in infos]
    if not ips:
        raise UserError("No se pudo encontrar esa dirección.")
    if not _allow_private() and any(not ip.is_global for ip in ips):
        raise UserError("Esa dirección no está permitida.")
    return ips[0]

def walled(url):
    u = urlparse(url)
    h = (u.hostname or "").lower()
    if h == "ancestors.familysearch.org":
        return False
    return any(w in h for w in WALLED)

async def safe_get(url, hops=4):
    """GET con protección contra SSRF: valida cada salto y se conecta a la IP ya validada."""
    for _ in range(hops + 1):
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise UserError("Escriba una dirección que empiece con https://")
        port = u.port or (443 if u.scheme == "https" else 80)
        if not _allow_private() and port not in (80, 443):
            raise UserError("Puerto no permitido.")
        ip = _resolve(u.hostname)
        host_ip = f"[{ip}]" if ip.version == 6 else str(ip)
        target = f"{u.scheme}://{host_ip}:{port}{u.path or '/'}" + (f"?{u.query}" if u.query else "")
        try:
            async with httpx.AsyncClient(timeout=25, follow_redirects=False) as c:
                async with c.stream("GET", target, headers={"Host": u.netloc, "User-Agent": UA, "Accept": "text/html,text/plain,application/json;q=0.9,*/*;q=0.5"},
                                    extensions={"sni_hostname": u.hostname}) as r:
                    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                        url = urljoin(url, r.headers["location"])
                        continue
                    if r.status_code in (401, 403):
                        raise UserError("La página exige iniciar sesión o bloquea el acceso automático.")
                    if r.status_code == 429:
                        raise UserError("La página limitó las consultas. Intente más tarde.")
                    if r.status_code >= 400:
                        raise UserError(f"La página respondió con error {r.status_code}.")
                    buf = bytearray()
                    async for chunk in r.aiter_bytes():
                        buf += chunk
                        if len(buf) > MAX_BYTES:
                            raise UserError("La página es demasiado grande.")
                    return url, r.headers.get("content-type", ""), bytes(buf)
        except httpx.HTTPError:
            raise UserError("No se pudo conectar con esa página.")
    raise UserError("Demasiadas redirecciones.")

class _P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0; self.text = []; self.title = ""; self.in_title = False; self.meta = {}; self.ld = []; self.in_ld = False
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title": self.in_title = True
        elif tag == "meta" and a.get("property"): self.meta[a["property"]] = a.get("content", "")
        elif tag == "script" and "ld+json" in (a.get("type") or ""): self.in_ld = True; self.ld.append("")
        elif tag in ("script", "style", "noscript", "svg", "nav", "footer"): self.skip += 1
        elif tag in ("p", "br", "li", "tr", "div", "h1", "h2", "h3", "h4"): self.text.append("\n")
    def handle_endtag(self, tag):
        if tag == "title": self.in_title = False
        elif tag == "script" and self.in_ld: self.in_ld = False
        elif tag in ("script", "style", "noscript", "svg", "nav", "footer") and self.skip: self.skip -= 1
    def handle_data(self, d):
        if self.in_title: self.title += d
        elif self.in_ld: self.ld[-1] += d
        elif not self.skip and d.strip(): self.text.append(d.strip() + " ")

def _persons_ld(nodes, url, title):
    out = []
    def walk(n):
        if isinstance(n, list):
            for x in n: walk(x)
        elif isinstance(n, dict):
            t = n.get("@type")
            if t == "Person" or (isinstance(t, list) and "Person" in t):
                out.append(n)
            for v in n.values():
                if isinstance(v, (list, dict)): walk(v)
    walk(nodes)
    res = []
    for n in out[:50]:
        nm = n.get("name") or " ".join(x for x in (n.get("givenName"), n.get("familyName")) if x)
        if not isinstance(nm, str) or not nm.strip(): continue
        given, fam = n.get("givenName"), n.get("familyName")
        if not (isinstance(given, str) and isinstance(fam, str)):
            parts = nm.split(); given, fam = (" ".join(parts[:-2]) or parts[0], " ".join(parts[-2:]) if len(parts) > 2 else (parts[1] if len(parts) == 2 else ""))
        place = lambda k: (n.get(k) or {}).get("name", "") if isinstance(n.get(k), dict) else (n.get(k) if isinstance(n.get(k), str) else "")
        g = str(n.get("gender", "")).lower()
        res.append({"id": uuid.uuid4().hex[:14], "nombres": given, "apellidos": fam, "sexo": "F" if g.endswith("female") or g == "f" else "M",
                    "nacF": str(n.get("birthDate", ""))[:40], "nacL": place("birthPlace"), "defF": str(n.get("deathDate", ""))[:40], "defL": place("deathPlace"),
                    "vivo": False, "historia": str(n.get("description", ""))[:2000],
                    "fuentes": [{"titulo": title or url, "url": url, "fecha": ""}]})
    return res

def parse_page(url, ctype, raw):
    txt = raw.decode("utf-8", "replace") if not raw.startswith(b"\xff\xfe") else raw.decode("utf-16", "replace")
    head = txt.lstrip("\ufeff \r\n")[:12]
    if head.startswith("0 HEAD") or urlparse(url).path.lower().endswith((".ged", ".gedcom")):
        return {"kind": "gedcom", "text": txt}
    p = _P(); p.feed(txt)
    nodes = []
    for s in p.ld:
        try: nodes.append(json.loads(s))
        except Exception: pass
    title = (p.meta.get("og:title") or p.title).strip()
    people = _persons_ld(nodes, url, title)
    body = re.sub(r"\n\s*\n+", "\n", "".join(p.text)).strip()
    return {"kind": "personas" if people else "html", "personas": people, "title": title, "text": body[:30000], "image": p.meta.get("og:image", ""), "url": url}

# ---------- WikiTree ----------
def wt_key(url):
    u = urlparse(url)
    if (u.hostname or "").lower().endswith("wikitree.com"):
        m = re.match(r"^/wiki/([A-Za-z0-9ÁÉÍÓÚÑáéíóúñ_.\-%']+-\d+)$", u.path)
        if m: return m.group(1)
    return None

async def wt_get(params):
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(WT_API, params={**params, "appId": "RaicesFamiliares"}, headers={"User-Agent": UA})
    if r.status_code >= 400:
        raise UserError(f"WikiTree respondió {r.status_code}.")
    return r.json()

def _wt_people(js):
    out = []
    def walk(n):
        if isinstance(n, list):
            for x in n: walk(x)
        elif isinstance(n, dict):
            if "Name" in n and ("Id" in n or "FirstName" in n or "BirthDate" in n): out.append(n)
            for v in n.values():
                if isinstance(v, (list, dict)): walk(v)
    walk(js)
    seen, res = set(), []
    for d in out:
        k = str(d.get("Id") or d.get("Name"))
        if k not in seen: seen.add(k); res.append(d)
    return res

def _wt_date(s):
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", str(s or ""))
    if not m or m.group(1) == "0000": return ""
    y, mo, d = m.groups()
    return y if mo == "00" else f"{mo}/{y}" if d == "00" else f"{d}/{mo}/{y}"

def wt_person(d):
    first = d.get("FirstName") or d.get("RealName") or ""
    last = d.get("LastNameAtBirth") or d.get("LastNameCurrent") or ""
    bl, dl = d.get("BirthLocation") or "", d.get("DeathLocation") or ""
    return {"wid": str(d.get("Id") or ""), "nombres": first, "apellidos": last, "sexo": "F" if str(d.get("Gender", "")).lower().startswith("f") else "M",
            "nacF": _wt_date(d.get("BirthDate")), "nacL": bl, "defF": _wt_date(d.get("DeathDate")), "defL": dl,
            "pais": (bl or dl).split(",")[-1].strip() if (bl or dl) else "", "padre_w": str(d.get("Father") or "0"), "madre_w": str(d.get("Mother") or "0"),
            "living": str(d.get("IsLiving", "0")) == "1", "url": "https://www.wikitree.com/wiki/" + str(d.get("Name"))}

async def wt_tree(key, depth=4, direction="anc"):
    depth = max(1, min(int(depth), 8))
    js = []
    if direction in ("anc", "both"):
        js.append(await wt_get({"action": "getAncestors", "key": key, "depth": depth, "fields": "*"}))
    if direction in ("desc", "both"):
        js.append(await wt_get({"action": "getDescendants", "key": key, "depth": depth, "fields": "*"}))
    raw = [wt_person(d) for j in js for d in _wt_people(j)]
    uniq = {p["wid"]: p for p in raw if p["wid"] and not p["living"]}
    if not uniq: raise UserError("WikiTree no devolvió personas públicas para ese perfil.")
    ids = {w: uuid.uuid4().hex[:14] for w in uniq}
    out = []
    for w, p in uniq.items():
        out.append({"id": ids[w], "nombres": p["nombres"], "apellidos": p["apellidos"], "sexo": p["sexo"], "vivo": False, "nacF": p["nacF"], "nacL": p["nacL"],
                    "defF": p["defF"], "defL": p["defL"], "pais": p["pais"], "padre": ids.get(p["padre_w"], ""), "madre": ids.get(p["madre_w"], ""),
                    "fuentes": [{"titulo": "WikiTree " + p["url"].rsplit("/", 1)[-1], "url": p["url"], "fecha": ""}]})
    return out

async def import_url(url):
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")): raise UserError("Escriba una dirección que empiece con https://")
    key = wt_key(url)
    if key:
        return {"kind": "personas", "personas": await wt_tree(key, 4, "both"), "origin": "WikiTree " + key}
    if walled(url):
        raise UserError("Ese portal exige iniciar sesión y no se puede leer desde un servidor. Exporte su árbol como archivo GEDCOM desde su cuenta y súbalo en “Traer un árbol”.")
    final, ctype, raw = await safe_get(url)
    r = parse_page(final, ctype, raw); r["origin"] = urlparse(final).hostname or "enlace"
    return r
