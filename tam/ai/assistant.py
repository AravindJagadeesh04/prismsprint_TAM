"""Methodology assistant: a mini RAG with no LLM and no network, so answers are instant and cannot invent facts.

Index = (a) chunks of our own methodology (tam/ai/methodology.md) + (b) chunks built live from the user's current
estimate (inputs, sources, methods, SAM/SOM factors, flags). A question is ranked against the chunks with BM25 and the
best chunk(s) are returned verbatim. If nothing matches well it says so and lists what it can answer.
To change what the assistant knows, edit methodology.md.
"""
from __future__ import annotations

import math
import os
import re
from collections import Counter
from pathlib import Path
from typing import Optional

import requests

from .providers import LLMUnavailable

METHODOLOGY = (Path(__file__).parent / "methodology.md").read_text(encoding="utf-8")

STOP = set("tool a an the of to in on for and or is are was be it its this that these those do does did how what why when where which who "
           "can could should would will i you we my me our your us with as at by from about into than then so if not no".split())
# question words -> terms used in the methodology (the only "training" the retriever needs)
SYN = {
    "range": "monte carlo p10 p90 simulation", "uncertain": "monte carlo range low high", "uncertainty": "monte carlo range",
    "confidence": "monte carlo range p10 p90", "simulation": "monte carlo", "random": "monte carlo", "seed": "monte carlo seed",
    "differ": "triangulation gap 25% methods", "different": "triangulation gap methods", "disagree": "triangulation gap methods",
    "mismatch": "triangulation gap methods", "gap": "triangulation methods", "triangulate": "triangulation", "triangulation": "triangulation methods mean",
    "sensitive": "sensitivity tornado swing", "sensitivity": "tornado swing", "important": "sensitivity tornado", "biggest": "sensitivity tornado",
    "matters": "sensitivity tornado", "driver": "sensitivity tornado", "tornado": "sensitivity swing",
    "trust": "badge sourced derived assumption", "reliable": "badge sourced derived assumption", "accurate": "badge sourced derived assumption sources",
    "colour": "badge", "color": "badge", "badge": "sourced derived assumption user", "green": "sourced", "yellow": "derived", "red": "assumption",
    "source": "data sources census fred eia", "sources": "data sources census fred eia", "data": "data sources census fred eia snapshot",
    "where": "data sources", "census": "data sources", "offline": "snapshot data", "live": "data live api cache snapshot",
    "warning": "flags", "flag": "flags", "flags": "flags warning", "alert": "flags",
    "ai": "ai guardrails quote verified", "llm": "ai guardrails", "gemini": "ai guardrails", "hallucinate": "ai guardrails quote verified",
    "research": "ai research quote verified guardrails", "chatbot": "ai assistant", "assistant": "ai assistant",
    "tam": "total addressable market", "sam": "serviceable available market funnel", "som": "serviceable obtainable market funnel",
    "funnel": "tam sam som", "smaller": "funnel sam som shares", "narrow": "funnel sam som", "obtainable": "som funnel",
    "serviceable": "sam som funnel", "addressable": "tam", "win": "win rate som", "ramp": "ramp-up som", "capacity": "delivery capacity som",
    "channel": "channel reach sam", "reach": "channel reach sam", "coverage": "service-line coverage sam", "fit": "customer fit sam",
    "places": "places you serve sam", "regions": "places you serve sam", "geography": "places you serve sam geography",
    "formula": "formula top-down bottom-up methods", "calculate": "formula methods top-down bottom-up", "calculated": "formula methods top-down bottom-up",
    "compute": "formula methods", "work": "methods how to use", "works": "methods how to use", "method": "methods top-down bottom-up",
    "topdown": "top-down", "bottomup": "bottom-up", "supply": "top-down supply side", "demand": "bottom-up demand side",
    "spend": "annual spend external", "revenue": "industry revenue providers", "external": "external spend outsourced", "inhouse": "in-house external",
    "double": "double counting definitions external spend", "export": "export html json csv", "download": "export html json csv",
    "naics": "naics industries data pack", "industry": "industries naics data pack manual", "manual": "manual user-entered industries",
    "custom": "manual user-entered industries", "currency": "fx currency", "fx": "fx currency exchange",
    "slider": "inputs value source range", "assumption": "assumption range rationale badge", "proxy": "proxy sourced",
    "start": "how to use", "use": "how to use", "step": "how to use", "steps": "how to use", "guide": "how to use",
    "define": "definitions", "definition": "definitions",
}
UNKNOWN = ("I don't have that in our methodology or your current estimate, so I won't guess. "
           "I can explain how the TAM is calculated, the two methods, triangulation, the P10 to P90 range, sensitivity, "
           "SAM and SOM, input types and sources, flags, and how AI research is checked.")


def _stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _tok(text: str, expand: bool = False) -> list[str]:
    words = re.findall(r"[a-z0-9%\-]+", text.lower().replace("-", " ") if True else text.lower())
    out = []
    for w in words:
        if w in STOP:
            continue
        out.append(_stem(w))
        if expand and w in SYN:
            out += [_stem(x) for x in re.findall(r"[a-z0-9%]+", SYN[w]) if x not in STOP]
    return out


def _chunks_from_methodology() -> list[dict]:
    chunks, section, buf, pkw = [], "Overview", [], ""

    def flush(kind="para"):
        nonlocal buf, pkw
        t = " ".join(x.strip() for x in buf).strip()
        if t:
            m = re.match(r"^([^:]{2,60}):", t)          # "ramp-up: how far..." -> head term boosts matching
            chunks.append({"title": section, "text": t, "section": section, "kind": kind, "kw": ((m.group(1) + " ") * 3 if m else "") + pkw * 3})
        buf = []

    for line in METHODOLOGY.splitlines():
        if line.startswith("# "):
            continue
        if line.startswith("<!-- kw:"):             # hidden match keywords for the next chunk(s) of this section
            pkw = line[len("<!-- kw:"):].replace("-->", "").strip() + " "
            continue
        if line.startswith("## "):
            flush(); section = line[3:].strip(); pkw = ""; continue
        if re.match(r"^(- |\d+\. )", line):
            flush(); buf = [re.sub(r"^(- |\d+\. )", "", line)]; continue
        if not line.strip():
            flush(); continue
        buf.append(line)
    flush()
    return chunks


STATIC = _chunks_from_methodology()


def estimate_chunks(res: Optional[dict]) -> list[dict]:
    """Chunks describing the user's own, current estimate. 'kw' is extra match text that is not shown."""
    if not res:
        return []
    c = []
    t = res["tam"]["display"]
    meth = res.get("methods", [])
    c.append({"title": "Your estimate", "section": "Your estimate", "kind": "est",
              "kw": "my your estimate result tam total how big market size answer base number",
              "text": f"Your base TAM is {t['base']} for {res.get('base_year')}, with a range of {t['low']} (P10) to {t['high']} (P90). "
                      + " ".join(f"{m['label'].split(' - ')[0]} gives {m['display']}." for m in meth)})
    for m in meth:
        c.append({"title": f"Your {m['label'].split(' - ')[0]} calculation", "section": "Your estimate", "kind": "est",
                  "kw": "my your method calculation formula " + m["label"].lower(),
                  "text": f"{m['label']} = {m['display']}. Formula: {m['formula']}. {m.get('explain', '').strip()}"})
    gap = res["tam"].get("gap_pct")
    if gap is not None and len(meth) >= 2:
        ok = gap <= 0.25
        c.append({"title": "Why your two methods differ", "section": "Your estimate", "kind": "est",
                  "kw": "why my two methods differ disagree gap mismatch different triangulation",
                  "text": f"Your two methods differ by {gap:.0%} of their mean ("
                          + " vs ".join(m["display"] for m in meth) + "). "
                          + ("That is within the 25% tolerance, so they broadly agree." if ok else
                             "That is above the 25% tolerance, so check definitions first (provider revenue vs customer revenue, external vs total spend, the same customer definition in both), then the most sensitive inputs.")})
    funnel_inputs = [i for i in res.get("inputs", []) if i.get("group")]
    f = res.get("funnel")
    if f and funnel_inputs:
        sam = [i for i in funnel_inputs if i["group"] == "sam"]; som = [i for i in funnel_inputs if i["group"] == "som"]
        c.append({"title": "Why your SAM and SOM are smaller than the TAM", "section": "Your estimate", "kind": "est",
                  "kw": "why my sam som smaller lower less than tam funnel narrow shares factors",
                  "text": f"Your SAM is {f['sam']['display']['base']} = TAM x " + " x ".join(f"{i['label'].lower()} ({i['display']})" for i in sam)
                          + f". Your SOM is {f['som']['display']['base']} = SAM x " + " x ".join(f"{i['label'].lower()} ({i['display']})" for i in som)
                          + ". Each share is below 100%, so every step shrinks the market."})
    for i in res.get("inputs", []):
        if i["name"].endswith("_year") or i["name"] == "base_year":
            continue
        src = f" Source: {i['source_title']}." if i.get("source_title") else ""
        why = f" {i['rationale'].strip()}" if i.get("rationale") else ""
        calc = f" Calculation: {i['calc']}." if i.get("calc") else ""
        c.append({"title": f"Your input: {i['label']}", "section": "Your estimate", "kind": "est", "kw": "my your input value source",
                  "text": f"{i['label']} is {i.get('display')} ({i.get('kind')}).{src}{calc}{why}"})
    for fl in res.get("flags", []):
        c.append({"title": "Your flags", "section": "Your estimate", "kind": "est", "kw": "my your flag warning alert",
                  "text": f"{fl['level'].upper()}: {fl['msg']}"})
    return c


PERSONAL = re.compile(r"\b(my|mine|your|our|current|currently)\b", re.I)
MARKET_FIGURE = re.compile(r"\b(how (big|large|much)|market size|size of|(tam|sam|som|market|revenue|spend|growth) (of|for|in)\b)", re.I)


def _rank(question: str, chunks: list[dict]) -> list[tuple[float, dict]]:
    personal = bool(PERSONAL.search(question))
    q = _tok(question, expand=True)
    if not q:
        return []
    docs = [_tok(f"{c['title']} {c['title']} {c['text']} {c.get('kw', '')}") for c in chunks]
    avg = sum(map(len, docs)) / max(len(docs), 1)
    df = Counter(t for d in docs for t in set(d))
    n, scored = len(docs), []
    for c, d in zip(chunks, docs):
        tf, s = Counter(d), 0.0
        for t in set(q):
            if t in tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * tf[t] * 2.5 / (tf[t] + 1.5 * (0.25 + 0.75 * len(d) / avg))
        if c["kind"] == "est":
            s *= 1.7 if personal else 0.55
        scored.append((s, c))
    return sorted(scored, key=lambda x: -x[0])


def answer(question: str, history: Optional[list] = None, res: Optional[dict] = None, extra: str = "") -> dict:
    if MARKET_FIGURE.search(question) and not PERSONAL.search(question) and "calculat" not in question.lower():
        return {"text": "I explain how we size markets; I don't hold market figures for particular industries or countries. "
                        "To find a sourced figure, use the AI research mode: it checks every figure against the page it came from. "
                        "You can also ask how a figure is calculated, or about your own estimate.",
                "engine": "Methodology search", "sources": [], "related": _suggest(res)}
    chunks = STATIC + estimate_chunks(res)
    for q, needs, target, cap in FAQ:              # curated questions map straight to the section that answers them
        if question.strip() == q and (res or not needs):
            hit = [c for c in chunks if (c["title"] if c["kind"] == "est" else c["section"]) == target][:cap]
            if hit:
                return {"text": "\n\n".join(c["text"] for c in hit), "engine": "Methodology search",
                        "sources": [target], "related": []}
    if res and PERSONAL.search(question) and re.search(r"\b(tam|estimate|result|total|answer|number)\b", question, re.I) \
            and not re.search(r"\b(why|how|differ|flag|input|sam|som|method|source|range|assum)", question, re.I):
        e = next(c for c in chunks if c["title"] == "Your estimate")
        return {"text": e["text"], "engine": "Methodology search", "sources": ["Your estimate"],
                "related": ["Why are my two methods different?", "What are the flags on my estimate?", "How is the range calculated?"]}
    ranked = [(s, c) for s, c in _rank(question, chunks) if s > 0]
    if not ranked or ranked[0][0] < 1.2:
        return {"text": UNKNOWN, "engine": "Methodology search", "sources": [], "related": _suggest(res)}
    top_s, top = ranked[0]
    picked = [top]
    if top["kind"] == "est":                       # user's own numbers: add one close companion at most
        picked += [c for s, c in ranked[1:3] if c["kind"] == "est" and s >= 0.7 * top_s and c is not top][:1]
    else:                                          # same-section neighbours that also score well
        picked += [c for s, c in ranked[1:5] if c["section"] == top["section"] and c["kind"] != "est" and s >= 0.4 * top_s][:2]
    order = {id(c): n for n, c in enumerate(chunks)}
    picked.sort(key=lambda c: order[id(c)])        # keep the document's own order
    text = "\n\n".join(c["text"] for c in picked)
    used = {id(c) for c in picked}
    related = []
    for s, c in ranked[1:]:
        if id(c) not in used and c["title"] not in related and c["title"] != top["title"] and s >= 0.35 * top_s:
            related.append(c["title"])
        if len(related) == 3:
            break
    return {"text": text, "engine": "Methodology search", "sources": list(dict.fromkeys(c["title"] for c in picked)),
            "related": related}


def _suggest(res) -> list[str]:
    return ["How is the TAM calculated?", "What do SAM and SOM mean?", "How is the range calculated?"]


# ---------------------------------------------------------------- curated questions (answered by the search above)
FAQ = [  # (question, needs_estimate, section or estimate-chunk title that answers it, max chunks)
    ("What do TAM, SAM and SOM mean?", False, "Definitions", 3),
    ("How is the TAM calculated?", False, "The two methods", 9),
    ("What is the difference between top-down and bottom-up?", False, "The two methods", 9),
    ("What is triangulation?", False, "Triangulation", 9),
    ("How is the range calculated?", False, "Range (Monte Carlo)", 9),
    ("Which inputs matter most?", False, "Sensitivity (tornado)", 9),
    ("What do the green, yellow and red badges mean?", False, "Input types (colour badges)", 9),
    ("Where does the data come from?", False, "Data sources", 9),
    ("What is the formula from TAM to SAM to SOM?", False, "The funnel: TAM to SAM to SOM", 9),
    ("How do I avoid double counting?", False, "Avoiding double counting", 9),
    ("Can I trust the AI research?", False, "How AI is used, and how it is kept honest", 9),
    ("What flags can the tool raise?", False, "Flags the tool can raise", 9),
    ("What if my industry is not listed?", False, "If your industry is not listed", 9),
    ("How do I use the tool?", False, "How to use it", 9),
    ("What is my TAM?", True, "Your estimate", 1),
    ("Why are my two methods different?", True, "Why your two methods differ", 1),
    ("Why is my SOM smaller than my SAM?", True, "Why your SAM and SOM are smaller than the TAM", 1),
    ("What are the flags on my estimate?", True, "Your flags", 9),
]


def faq(has_estimate: bool) -> list[str]:
    return [q for q, needs, _, _ in FAQ if has_estimate or not needs]


# ---------------------------------------------------------------- free-text chat (Gemini, grounded)
SYSTEM = """You are the Prism TAM Sizer methodology assistant. Answer the user's question using ONLY the MATERIAL below:
(1) the methodology and (2) the user's current estimate. Rules:
- Be concise: at most 5 short sentences, or a short list. Plain language for a business reader.
- Never state a market statistic, percentage or dollar figure that is not in the material. If the user asks for a market
  figure, say it can be found with the AI research mode, which checks quotes against real pages, and do not guess one.
- If the material does not cover the question, say so plainly and say what it does cover. Do not invent methodology.
- When the user asks about their own estimate, use the numbers in CURRENT ESTIMATE exactly as written.
- Reply in plain text, no markdown headings."""


def _gemini(system: str, user: str) -> str:
    """Try each configured model in turn: free-tier quotas are per model, so a spent one just moves to the next."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise LLMUnavailable("no Gemini key")
    models = [m for m in (os.environ.get("GEMINI_MODEL"), "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                          "gemini-3.5-flash") if m]
    last = "no model"
    for model in dict.fromkeys(models):
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=60,
                              json={"systemInstruction": {"parts": [{"text": system}]},
                                    "contents": [{"role": "user", "parts": [{"text": user}]}],
                                    "generationConfig": {"temperature": 0.2}})
            if r.status_code != 200:
                last = f"{model} {r.status_code}"
                continue
            parts = r.json()["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if text:
                return text
        except Exception as e:
            last = f"{model}: {type(e).__name__}"
    raise LLMUnavailable(f"Gemini unavailable ({last})")


def estimate_context(res: Optional[dict]) -> str:
    if not res:
        return "No estimate has been calculated yet."
    t = res["tam"]["display"]
    L = [f"Base TAM {t['base']} (P10 {t['low']} to P90 {t['high']}), base year {res.get('base_year')}."]
    for m in res.get("methods", []):
        L.append(f"Method: {m['label']} = {m['display']}. Formula: {m['formula']}")
    if res.get("tam", {}).get("gap_pct") is not None:
        L.append(f"Methods differ by {res['tam']['gap_pct']:.0%} of their mean.")
    for i in res.get("inputs", []):
        src = f" source: {i['source_title']}" if i.get("source_title") else ""
        L.append(f"Input '{i['label']}' = {i.get('display')} [{i.get('kind')}]{src}")
    f = res.get("funnel")
    if f:
        L.append(f"SAM {f['sam']['display']['base']}, SOM {f['som']['display']['base']}.")
    for fl in res.get("flags", []):
        L.append(f"Flag ({fl['level']}): {fl['msg']}")
    return "\n".join(L)


def _nums(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*\.?\d*", text)}


def unsupported_numbers(reply: str, material: str, question: str) -> list[str]:
    ok = _nums(material) | _nums(question)
    bad = []
    for n in _nums(reply):
        if n in ok or (n.isdigit() and int(n) <= 12):
            continue
        if any(n in o or o in n for o in ok if len(o) >= 3 and len(n) >= 3):
            continue
        bad.append(n)
    return bad


def answer_free(question: str, history: Optional[list], res: Optional[dict]) -> dict:
    """Open question: Gemini answers from the methodology + current estimate. Falls back to the local search."""
    convo = "\n".join(f"{'User' if m.get('role') == 'user' else 'Assistant'}: {m.get('text', '')}"
                      for m in (history or [])[-6:])
    material = f"METHODOLOGY:\n{METHODOLOGY}\n\nCURRENT ESTIMATE:\n{estimate_context(res)}"
    user = f"{material}\n\nCONVERSATION SO FAR:\n{convo or '(none)'}\n\nUSER QUESTION: {question}"
    try:
        text = _gemini(SYSTEM, user)
        bad = unsupported_numbers(text, material, question)
        if bad:
            text += (f"\n\nNote: the figure(s) {', '.join(bad[:4])} are not in the methodology or your estimate, "
                     "so treat them as unverified.")
        return {"text": text, "engine": "Gemini (grounded in our methodology)", "sources": [], "related": []}
    except LLMUnavailable as e:
        r = answer(question, history, res)
        r["text"] = f"(AI chat is unavailable right now: {e}. Showing the closest match from our methodology.)\n\n" + r["text"]
        return r
