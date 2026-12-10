"""Where AI is used, and the guardrails around each use.

The AI never does arithmetic and never supplies a number that reaches the TAM unchecked:
  1. interpret_query   - free-text question -> sector/segment/geo/year (validated against the catalogue)
  2. extract_figure    - read a source page, propose a figure + verbatim quote -> code verifies quote & number
  3. explain_input     - plain-English rationale for an assumption (labelled AI-generated)
  4. narrate           - one-paragraph summary; every number in it must appear in the computed results
Each task has a deterministic fallback so the app works with TAM_LLM_PROVIDER=none.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional

from .providers import LLMUnavailable, Provider, get_provider

PRODUCT_HINTS = ["product", "products", "goods", "tea", "coffee", "device", "hardware", "equipment sales",
                 "food", "beverage", "apparel", "car", "phone"]
GEO_HINTS = {"US": ["usa", "us", "u.s.", "united states", "america"], "IN": ["india"], "GB": ["uk", "united kingdom", "britain"]}


# --------------------------------------------------------------------------- 1. interpret
def _rules_interpret(question: str, sectors: dict) -> dict:
    q = question.lower()
    scores = {sid: sum(1 for k in c.get("keywords", []) if k in q) for sid, c in sectors.items()}
    best = max(scores, key=scores.get) if scores else None
    years = [int(y) for y in re.findall(r"\b(20[0-4]\d)\b", q)]
    geo = next((code for code, words in GEO_HINTS.items() if any(re.search(rf"\b{re.escape(w)}\b", q) for w in words)), None)
    notes = []
    if any(re.search(rf"\b{re.escape(w)}\b", q) for w in PRODUCT_HINTS):
        notes.append("The question mentions physical products. This tool sizes services, so it will size the "
                     "related service market, or this needs a product-market config.")
    seg = None
    if best:
        segs = sectors[best].get("segments", {})
        if "government" in q and "business_and_government" in segs:
            seg = "business_and_government"
    return {"sector_id": best if best and scores[best] > 0 else None, "segment": seg, "geography": geo,
            "base_year": years[0] if years else None, "is_service": not notes, "notes": notes,
            "confidence": "high" if best and scores[best] >= 2 else ("medium" if best and scores[best] == 1 else "low")}


def interpret_query(question: str, sectors: dict, provider: Optional[Provider] = None) -> dict:
    provider = provider or get_provider()
    rules = _rules_interpret(question, sectors)
    if not provider.available:
        return {**rules, "engine": "rules"}
    catalogue = "\n".join(
        f"- id={sid}: {c['name']} (NAICS {c.get('naics', '?')}, geography {c['geography']['code']}); "
        f"segments: {', '.join(c.get('segments', {}) or ['default'])}" for sid, c in sectors.items())
    system = ("You route market-sizing questions to a fixed catalogue of sector models. Reply with JSON only: "
              '{"sector_id": str|null, "segment": str|null, "geography": ISO2|null, "base_year": int|null, '
              '"is_service": bool, "notes": [str], "confidence": "high"|"medium"|"low"}. '
              "Choose sector_id ONLY from the catalogue, or null if none fits. Never invent market figures.")
    try:
        out = provider.chat_json(system, f"Catalogue:\n{catalogue}\n\nQuestion: {question}\nToday: {date.today()}")
    except (LLMUnavailable, ValueError) as e:
        return {**rules, "engine": "rules", "notes": rules["notes"] + [f"LLM unavailable, used rules ({e})"]}
    # Guard: never trust ids that are not in the catalogue
    if out.get("sector_id") not in sectors:
        out["sector_id"] = rules["sector_id"]
    sid = out.get("sector_id")
    if sid and out.get("segment") not in (sectors[sid].get("segments") or {}):
        out["segment"] = None
    by = out.get("base_year")
    out["base_year"] = by if isinstance(by, int) and 2000 <= by <= 2040 else rules["base_year"]
    out["notes"] = list(out.get("notes") or []) + rules["notes"]
    return {**rules, **out, "engine": provider.label()}


# --------------------------------------------------------------------------- 2. extract + verify
_SCALE = {"thousand": 1e3, "million": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9, "trillion": 1e12}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def numbers_in(text: str) -> list[float]:
    out = []
    for m in re.finditer(r"(\d[\d,]*\.?\d*)\s*(thousand|million|billion|trillion|mn|bn)?", text, re.I):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        out.append(v * _SCALE.get((m.group(2) or "").lower(), 1))
    return out


def verify_extraction(source_text: str, quote: str, value: float, rel_tol: float = 0.005) -> dict:
    """Code-side check that an AI-extracted figure is really in the source.
    1) the quote must appear verbatim (whitespace-insensitive) in the page text;
    2) the claimed value must match a number inside that quote (allowing million/billion words)."""
    if not quote or _norm(quote) not in _norm(source_text):
        return {"verified": False, "reason": "quote not found verbatim in source text"}
    nums = numbers_in(quote)
    for n in nums:
        for mult in (1, 1e3, 1e6, 1e9):  # tables often state units in a header ("$ millions")
            if n and abs(n * mult - value) <= rel_tol * abs(value):
                return {"verified": True, "reason": f"value matches '{n:g}' in quote (x{mult:g})"}
    return {"verified": False, "reason": f"value {value:g} not found among numbers in quote {nums[:5]}"}


def extract_figure(source_text: str, what: str, provider: Optional[Provider] = None) -> dict:
    provider = provider or get_provider()
    if not provider.available:
        return {"verified": False, "reason": "No LLM configured. Enter the figure manually with its source."}
    system = ("Extract ONE figure from the source text. Reply JSON: "
              '{"value": number, "unit": str, "year": str|null, "quote": str}. '
              "'quote' MUST be copied verbatim from the text and contain the number. "
              'If the figure is not present reply {"value": null}.')
    try:
        out = provider.chat_json(system, f"Find: {what}\n\nSOURCE TEXT:\n{source_text[:12000]}")
    except (LLMUnavailable, ValueError) as e:
        return {"verified": False, "reason": str(e)}
    if out.get("value") is None:
        return {"verified": False, "reason": "model reports figure not present", **out}
    try:
        value = float(out["value"])
    except (TypeError, ValueError):
        return {"verified": False, "reason": "non-numeric value", **out}
    return {**out, "value": value, **verify_extraction(source_text, out.get("quote", ""), value)}


# --------------------------------------------------------------------------- 3. explain
def explain_input(ri, sector: dict, provider: Optional[Provider] = None) -> dict:
    provider = provider or get_provider()
    fallback = {"text": ri.rationale or "No rationale recorded.", "engine": "config"}
    if not provider.available:
        return fallback
    system = ("You are a market-sizing analyst. In at most 3 sentences, explain why this assumption range is "
              "reasonable and what evidence would tighten it. Do NOT state new statistics or cite sources.")
    user = (f"Sector: {sector['name']} ({sector['geography']['name']}).\nAssumption: {ri.label} = {ri.value} "
            f"{ri.unit} (range {ri.low}-{ri.high}).\nAnalyst note: {ri.rationale}")
    try:
        return {"text": provider.chat(system, user).strip(), "engine": provider.label()}
    except LLMUnavailable:
        return fallback


# --------------------------------------------------------------------------- 4. narrate
def facts_from_result(r) -> dict:
    from ..report import money

    def _fmt_money(v, cur):
        return money(v, cur, r.fx)

    f = {"sector": r.sector["name"], "geography": r.sector["geography"]["name"], "base_year": r.base_year,
         "segment": (r.sector.get("segments", {}).get(r.segment, {}) or {}).get("label", r.segment),
         "tam_base": _fmt_money(r.base, r.currency) if r.base else "n/a",
         "range_p10_p90": f"{_fmt_money(r.low, r.currency)} to {_fmt_money(r.high, r.currency)}" if r.low else "n/a",
         "methods": {m.label: _fmt_money(m.value, r.currency) for m in r.methods.values() if m.value},
         "gap": f"{r.gap_pct:.0%}" if r.gap_pct is not None else "n/a"}
    top = max((t for m in r.methods.values() for t in m.tornado), key=lambda t: t["swing"], default=None)
    if top:
        f["most_sensitive_input"] = top["label"]
    return f


def _template_narrative(f: dict) -> str:
    meth = "; ".join(f"{k}: {v}" for k, v in f["methods"].items())
    s = (f"The estimated {f['base_year']} TAM for {f['sector'].lower()} in {f['geography']} "
         f"({f['segment']}) is {f['tam_base']}, with a P10 to P90 range of {f['range_p10_p90']}. "
         f"Two independent methods were used ({meth}), and they differ by {f['gap']}.")
    if f.get("most_sensitive_input"):
        s += f" The estimate is most sensitive to: {f['most_sensitive_input'].lower()}."
    return s


def narrate(r, provider: Optional[Provider] = None) -> dict:
    provider = provider or get_provider()
    f = facts_from_result(r)
    fallback = {"text": _template_narrative(f), "engine": "template", "verified": True}
    if not provider.available or r.base is None:
        return fallback
    system = ("Write a crisp 3-4 sentence executive summary of this market-sizing result for a consulting "
              "audience. Use ONLY the numbers given in FACTS, formatted exactly as given. Add no other numbers.")
    try:
        text = provider.chat(system, f"FACTS: {f}").strip()
    except LLMUnavailable:
        return fallback
    # Numbers guard: every number in the AI text must come from the facts.
    allowed = set(numbers_in(str(f)))
    bad = [n for n in numbers_in(text) if not any(abs(n - a) <= 1e-6 * max(1, abs(a)) for a in allowed)]
    if bad:
        return {**fallback, "note": f"AI summary rejected (introduced numbers {bad[:3]}); template used."}
    return {"text": text, "engine": provider.label(), "verified": True}
