"""Asistente opcional: llama a la API de Anthropic desde el servidor (la clave nunca llega al navegador)."""
import os
import httpx

API = "https://api.anthropic.com/v1/messages"

def enabled():
    return bool(os.getenv("ANTHROPIC_API_KEY"))

async def ask(messages, images, web_search):
    key = os.environ["ANTHROPIC_API_KEY"]
    msgs = []
    for i, m in enumerate(messages):
        role = m.get("role") if m.get("role") in ("user", "assistant") else "user"
        content = [{"type": "text", "text": str(m.get("content", ""))[:200000]}]
        if images and i == len(messages) - 1 and role == "user":
            content = [{"type": "image", "source": {"type": "base64", "media_type": im["media_type"], "data": im["data"]}}
                       for im in images[:4] if im.get("media_type") in ("image/jpeg", "image/png", "image/webp", "image/gif")] + content
        msgs.append({"role": role, "content": content})
    body = {"model": os.getenv("AI_MODEL", "claude-sonnet-5-5"), "max_tokens": 4096, "messages": msgs}
    if web_search:
        body["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}]
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(API, json=body, headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
    if r.status_code >= 400:
        raise RuntimeError(f"La API de IA respondió {r.status_code}")
    text, sources = [], []
    for b in r.json().get("content", []):
        if b.get("type") == "text":
            text.append(b.get("text", ""))
        elif b.get("type") == "web_search_tool_result" and isinstance(b.get("content"), list):
            for x in b["content"]:
                if x.get("url", "").startswith("https://"):
                    sources.append({"url": x["url"], "title": x.get("title", "")})
    return "".join(text), list({s["url"]: s for s in sources}.values())
