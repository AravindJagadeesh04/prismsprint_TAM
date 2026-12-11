"""AI research: find a sourced figure for ONE input on the open web.

search (Gemini + Google Search grounding when GEMINI_API_KEY is set, else Brave Search API) -> fetch top pages -> keep the passages that mention the topic and a number ->
local LLM proposes a figure + verbatim quote -> code verifies the quote is on the page and the number is in
the quote (tasks.verify_extraction). Anything unverified is dropped, so nothing unchecked reaches the TAM.
"""
from __future__ import annotations

import json
import os
import html as htmllib
import re
from contextvars import ContextVar
from datetime import date
from typing import Optional
from urllib.parse import urlparse

import requests

from .providers import LLMUnavailable, Provider, get_provider
from .tasks import verify_extraction

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
SKIP = ("youtube.com", "facebook.com", "linkedin.com", "pinterest.com", "reddit.com", "x.com", "twitter.com")
MAX_PAGES = 5
# What each kind of input must mean, so a figure for the wrong thing is not accepted (these cause double counting).
DEFINITIONS = {
    "industry_revenue": "revenue earned by the PROVIDERS of the service (what sellers take in), NOT the revenue of the customers' industry",
    "market_revenue": "revenue earned by the PROVIDERS of the service (what sellers take in), NOT the revenue of the customers' industry",
    "customer_share": "share of provider revenue that comes from the target customer group, matching the customer definition used for the customer count",
    "segment_share": "share of provider revenue that comes from the target customer group, matching the customer definition used for the customer count",
    "customers": "count of target customers using the SAME customer definition as the revenue-share input",
    "annual_spend": "EXTERNAL spend only: what a buying customer pays outside providers per year, excluding in-house costs",
    "spend_per_sqft": "EXTERNAL contractor spend per square foot of space that is outsourced, excluding in-house costs",
    "adoption_share": "share of target customers that pay an outside provider (not in-house)",
    "outsourced_share": "share of floorspace cleaned by outside contractors rather than in-house staff",
}


# Progress reporting: the job runner (tam/jobs.py) sets a callback; direct callers get a no-op.
PROGRESS: ContextVar = ContextVar("research_progress", default=None)


def _p(pct: float, text: str) -> None:
    cb = PROGRESS.get()
    if cb:
        cb(int(pct), text)


def _host(u: str) -> str:
    return (urlparse(u).hostname or u).removeprefix("www.")


def _defn(ri, context: str = "") -> str:
    d = DEFINITIONS.get(ri.name)
    out = f" Definition required: {d}. Reject figures that measure something else." if d else ""
    ctx = re.sub(r"[^\w\s,;:()/&%.-]", "", context or "")[:300].strip()   # user text: strip odd characters
    if ctx:
        out += f" The user's target customers are: {ctx}. Prefer figures for that group."
    return out
# Scraped search results can be spam, so only reputable publishers are ever fetched (plus any .gov / .edu site).
TRUSTED = ("census.gov", "bls.gov", "bea.gov", "eia.gov", "fred.stlouisfed.org", "worldbank.org", "imf.org", "oecd.org",
           "un.org", "ibisworld.com", "statista.com", "grandviewresearch.com", "mordorintelligence.com",
           "marketsandmarkets.com", "fortunebusinessinsights.com", "precedenceresearch.com", "researchandmarkets.com",
           "alliedmarketresearch.com", "straitsresearch.com", "technavio.com", "verifiedmarketresearch.com",
           "expertmarketresearch.com", "imarcgroup.com", "marketresearch.com", "ibef.org", "mckinsey.com",
           "deloitte.com", "pwc.com", "bain.com", "bcg.com", "forbes.com", "reuters.com", "bloomberg.com", "wikipedia.org",
           "sba.gov", "ec.europa.eu", "ons.gov.uk", "investopedia.com")


def trusted(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host.endswith((".gov", ".edu", ".gov.uk", ".gov.in", ".nic.in")) or any(host == d or host.endswith("." + d) for d in TRUSTED)


class SearchUnavailable(RuntimeError):
    pass


def search(query: str, n: int = 8) -> list[dict]:
    """Brave Search API (free tier, needs BRAVE_API_KEY). Reputable publishers are ranked first."""
    key = os.environ.get("BRAVE_API_KEY", "").strip()
    if not key:
        raise SearchUnavailable("No BRAVE_API_KEY set. Add it to tam-tool/.env and restart.")
    r = requests.get("https://api.search.brave.com/res/v1/web/search", timeout=15,
                     params={"q": query, "count": 15, "country": "us", "search_lang": "en", "safesearch": "strict"},
                     headers={"X-Subscription-Token": key, "Accept": "application/json"})
    if r.status_code in (401, 403):
        raise SearchUnavailable("Brave rejected the API key (check BRAVE_API_KEY).")
    if r.status_code == 429:
        raise SearchUnavailable("Brave rate limit reached (free tier: 1 request/second, ~2,000/month). Try again shortly.")
    r.raise_for_status()
    out, seen = [], set()
    for x in (r.json().get("web") or {}).get("results", []):
        url = x.get("url", "")
        if not url.startswith("http") or url in seen or url.lower().endswith(".pdf") \
                or any(s in urlparse(url).netloc for s in SKIP):
            continue
        seen.add(url)
        out.append({"url": url, "title": htmllib.unescape(re.sub(r"<[^>]+>", "", x.get("title", ""))).strip()})
    out.sort(key=lambda h: not trusted(h["url"]))   # stable: trusted publishers first
    return out[:n]


def page_text(url: str) -> str:
    r = requests.get(url, headers=UA, timeout=15)
    r.raise_for_status()
    if "html" not in r.headers.get("content-type", "html"):
        return ""
    t = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header)[^>]*>.*?</\1>", " ", r.text)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", htmllib.unescape(t)).strip()


def passages(text: str, keywords: list[str], want_pct: bool, size: int = 2200) -> str:
    """Pick the windows of a long page that mention the topic AND a number, so the small model sees little text."""
    low, hits = text.lower(), []
    for k in keywords:
        for m in re.finditer(re.escape(k), low):
            win = text[max(0, m.start() - 350): m.start() + 450]
            if re.search(r"%|percent" if want_pct else r"\d{2,}", win):
                hits.append(m.start())
    if not hits:
        return ""
    out, last = [], -10_000
    for h in sorted(hits):
        if h - last > 800:
            out.append(text[max(0, h - 350): h + 450])
            last = h
        if sum(map(len, out)) >= size:
            break
    return "\n...\n".join(out)


def _keywords(label: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z]{4,}", label.lower()) if w not in {"per", "year", "share", "rate", "with", "from"}]
    return list(dict.fromkeys([label.lower()] + words))


def _gemini_research(sector: dict, ri, base_year: int, base: dict, context: str = "") -> dict:
    """Gemini + Google Search grounding finds the figure; code then re-reads the cited pages and checks the quote."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
    is_pct = ri.unit in ("share", "%/yr")
    geo, name = sector["geography"]["name"], sector["name"]
    unit_hint = "a PERCENTAGE number (e.g. 4.5 for 4.5%)" if is_pct else f"a number in {ri.unit or 'plain units'}"
    prompt = (f"Find a published figure for: {ri.label}\nIndustry: {name}. Geography: {geo}. Around {base_year}.{_defn(ri, context)}\n"
              f"Report the value as {unit_hint}. Use a reputable source (government statistics, industry research firm). "
              "Do not estimate or calculate: the figure must be stated on the page. "
              'Reply with ONLY this JSON: {"value": number|null, "year": str|null, "quote": "<sentence copied '
              'character-for-character from the source page that contains the number>", "source_url": str}. '
              'If no source states it, reply {"value": null}.')
    _p(10, "Asking AI to search the web")
    try:
        r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                          headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=90,
                          json={"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}],
                                "generationConfig": {"temperature": 0}})
    except Exception as e:
        return {**base, "status": "error", "message": f"Gemini request failed: {e}"}
    if r.status_code in (400, 401, 403):
        return {**base, "status": "error", "message": f"Gemini rejected the request ({r.status_code}): "
                                                      f"{r.json().get('error', {}).get('message', '')[:160]}"}
    if r.status_code == 429:   # no free quota for Google Search grounding: read suggested pages instead
        return _gemini_pages(sector, ri, base_year, base, key, model, context)
    try:
        r.raise_for_status()
        cand = r.json()["candidates"][0]
        text = "".join(p.get("text", "") for p in cand["content"]["parts"])
    except Exception as e:
        return {**base, "status": "error", "message": f"Gemini returned no answer ({type(e).__name__})."}
    m = re.search(r"\{.*\}", text, re.S)
    try:
        out = json.loads(m.group(0)) if m else {}
    except ValueError:
        out = {}
    if out.get("value") is None:
        return {**base, "status": "none", "tried": [], "message": "Gemini found no source that states this figure."}
    try:
        value = float(out["value"])
    except (TypeError, ValueError):
        return {**base, "status": "none", "tried": [], "message": "Gemini returned a non-numeric value."}
    chunks = [c.get("web", {}) for c in cand.get("groundingMetadata", {}).get("groundingChunks", [])]
    urls = [out["source_url"]] if str(out.get("source_url", "")).startswith("http") else []
    urls += [c["uri"] for c in chunks if c.get("uri")]
    tried = []
    srcs = list(dict.fromkeys(urls))[:6]
    for k, u in enumerate(srcs):
        _p(35 + 60 * k / max(1, len(srcs)), f"Checking source {k + 1} of {len(srcs)}: {_host(u)}")
        try:
            rr = requests.get(u, headers=UA, timeout=15, allow_redirects=True)
            rr.raise_for_status()
            page = re.sub(r"(?s)<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", rr.text))
            page = re.sub(r"\s+", " ", htmllib.unescape(page))
            final = rr.url
        except Exception as e:
            tried.append({"url": u, "result": f"could not read ({type(e).__name__})"})
            continue
        v = verify_extraction(page, str(out.get("quote", "")), value)
        if not v["verified"]:
            tried.append({"url": final, "result": f"rejected: {v['reason']}"})
            continue
        proposed = value / 100 if is_pct else value
        if ri.unit == "share" and not 0 <= proposed <= 1:
            return {**base, "status": "none", "tried": tried, "message": "Figure was outside 0-100%, rejected."}
        title = next((c.get("title") for c in chunks if c.get("uri") == u), "") or urlparse(final).netloc
        return {**base, "status": "found", "tried": tried,
                "proposal": {"value": proposed, "quote": out["quote"], "year": out.get("year"), "url": final,
                             "title": title, "retrieved_at": date.today().isoformat(), "check": v["reason"],
                             "engine": f"Gemini {model} + Google Search"}}
    return {**base, "status": "none", "tried": tried,
            "message": "Gemini named a figure, but its quote could not be confirmed on the cited page, so it was dropped."}


def _gemini_call(key: str, model: str, prompt: str) -> str:
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                      headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=90,
                      json={"contents": [{"parts": [{"text": prompt}]}],
                            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}})
    if r.status_code == 429:
        raise SearchUnavailable("Gemini quota reached. Try again later.")
    r.raise_for_status()
    return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])


def _gemini_pages(sector: dict, ri, base_year: int, base: dict, key: str, model: str, context: str = "") -> dict:
    """Free-tier mode. Gemini proposes likely pages (from its own knowledge, so some will be wrong), code fetches
    them, Gemini reads the text, and the same verbatim-quote check applies. A wrong guess just fails the check."""
    is_pct = ri.unit in ("share", "%/yr")
    geo, name = sector["geography"]["name"], sector["name"]
    unit_hint = "a PERCENTAGE number (e.g. 4.5 for 4.5%)" if is_pct else f"a number in {ri.unit or 'plain units'}"
    _p(8, "Asking AI which sources are likely to have this figure")
    try:
        urls = json.loads(_gemini_call(key, model, (
            f"List 8 real, specific web page URLs (not homepages) from reputable publishers (government statistics, "
            f"industry research firms) that likely state: {ri.label}, for {name} in {geo}, around {base_year}.{_defn(ri, context)} "
            "JSON array of strings only.")))
    except SearchUnavailable as e:
        return {**base, "status": "error", "message": str(e)}
    except Exception as e:
        return {**base, "status": "error", "message": f"Gemini could not suggest sources ({type(e).__name__})."}
    tried = []
    cand = [x for x in urls if isinstance(x, str) and x.startswith("http")][:MAX_PAGES + 3]
    for k, u in enumerate(cand):
        _p(15 + 80 * k / max(1, len(cand)), f"Reading source {k + 1} of {len(cand)}: {_host(u)}")
        try:
            text = page_text(u)
        except Exception as e:
            tried.append({"url": u, "result": f"could not read ({type(e).__name__})"})
            continue
        snippet = passages(text, _keywords(ri.label) + _keywords(name), is_pct, size=6000)
        if not snippet:
            tried.append({"url": u, "result": "no relevant passage"})
            continue
        _p(15 + 80 * (k + 0.5) / max(1, len(cand)), f"Extracting and checking the figure from {_host(u)}")
        try:
            out = json.loads(_gemini_call(key, model, (
                f"From the TEXT only, extract: {ri.label} for {name} in {geo} (around {base_year}), as {unit_hint}.{_defn(ri, context)} "
                'Reply JSON {"value": number|null, "year": str|null, "quote": str}. "quote" must be copied '
                "character-for-character from the text and contain the number. Never estimate or calculate; "
                'if the text does not state this exact figure reply {"value": null}.\n\nTEXT:\n' + snippet)))
        except SearchUnavailable as e:
            return {**base, "status": "error", "message": str(e), "tried": tried}
        except Exception as e:
            tried.append({"url": u, "result": f"AI error ({type(e).__name__})"})
            continue
        if out.get("value") is None:
            tried.append({"url": u, "result": "figure not stated"})
            continue
        try:
            value = float(out["value"])
        except (TypeError, ValueError):
            tried.append({"url": u, "result": "non-numeric"})
            continue
        v = verify_extraction(snippet, str(out.get("quote", "")), value)
        if not v["verified"]:
            tried.append({"url": u, "result": f"rejected: {v['reason']}"})
            continue
        proposed = value / 100 if is_pct else value
        if ri.unit == "share" and not 0 <= proposed <= 1:
            tried.append({"url": u, "result": "rejected: share outside 0-100%"})
            continue
        return {**base, "status": "found", "tried": tried,
                "proposal": {"value": proposed, "quote": out["quote"], "year": out.get("year"), "url": u,
                             "title": urlparse(u).netloc, "retrieved_at": date.today().isoformat(),
                             "check": v["reason"], "engine": f"Gemini {model} (pages read and quote-checked)"}}
    return {**base, "status": "none", "tried": tried,
            "message": "No suggested page gave a figure that passed the quote check. Keep the default or enter your own."}


def research_input(sector: dict, ri, base_year: int, provider: Optional[Provider] = None, context: str = "") -> dict:
    """Return {"input", "label", "status": "found"|"none"|"error", "proposal": {...}, "tried": [...]}."""
    provider = provider or get_provider()
    base = {"input": ri.name, "label": ri.label, "unit": ri.unit, "current": ri.value}
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return _gemini_research(sector, ri, base_year, base, context)
    if not provider.available:
        return {**base, "status": "error", "message": "No AI provider is configured (set TAM_LLM_PROVIDER=ollama)."}
    is_pct = ri.unit in ("share", "%/yr")
    geo, name = sector["geography"]["name"], sector["name"]
    query = f"{name} {geo} {ri.label} {'percent' if is_pct else ''} {base_year}".replace("  ", " ").strip()
    _p(8, "Searching the web")
    try:
        hits = search(query)
    except SearchUnavailable as e:
        return {**base, "status": "error", "message": str(e)}
    except Exception as e:
        return {**base, "status": "error", "message": f"Web search failed: {e}"}
    unit_hint = ("a PERCENTAGE (e.g. 4.5 for 4.5%)" if is_pct else f"a number in {ri.unit or 'plain units'}")
    system = ("You extract ONE market figure from web text. Reply JSON only: "
              '{"value": number|null, "unit_text": str, "year": str|null, "quote": str}. '
              "'quote' MUST be copied character-for-character from the text and contain the number. "
              "Use ONLY the text given. If the text does not state this exact figure for this industry and "
              'geography, reply {"value": null}. Never estimate or calculate.')
    tried = []
    for k, h in enumerate(hits[:MAX_PAGES]):
        _p(15 + 80 * k / max(1, min(MAX_PAGES, len(hits))), f"Reading source {k + 1} of {min(MAX_PAGES, len(hits))}: {_host(h['url'])}")
        try:
            text = page_text(h["url"])
        except Exception as e:
            tried.append({**h, "result": f"could not read ({type(e).__name__})"})
            continue
        snippet = passages(text, _keywords(ri.label), is_pct)
        if not snippet:
            tried.append({**h, "result": "no relevant passage"})
            continue
        try:
            out = provider.chat_json(system, f"Find: {ri.label} for {name} in {geo} (about {base_year}). "
                                             f"Report it as {unit_hint}.{_defn(ri, context)}\n\nTEXT:\n{snippet}")
        except (LLMUnavailable, ValueError) as e:
            tried.append({**h, "result": f"AI error: {e}"})
            if isinstance(e, LLMUnavailable):
                return {**base, "status": "error", "message": str(e), "tried": tried}
            continue
        if out.get("value") is None:
            tried.append({**h, "result": "figure not stated"})
            continue
        try:
            value = float(out["value"])
        except (TypeError, ValueError):
            tried.append({**h, "result": "non-numeric"})
            continue
        v = verify_extraction(snippet, str(out.get("quote", "")), value)
        if not v["verified"]:
            tried.append({**h, "result": f"rejected: {v['reason']}"})
            continue
        proposed = value / 100 if is_pct else value
        if ri.unit == "share" and not 0 <= proposed <= 1:
            tried.append({**h, "result": "rejected: share outside 0-100%"})
            continue
        return {**base, "status": "found", "tried": tried,
                "proposal": {"value": proposed, "quote": out["quote"], "year": out.get("year"), "url": h["url"],
                             "title": h["title"], "retrieved_at": date.today().isoformat(),
                             "check": v["reason"], "engine": provider.label()}}
    return {**base, "status": "none", "tried": tried,
            "message": "No page gave a figure that passed the quote check. Keep the default or enter your own."}
