"""One JSON-in / JSON-out entry point shared by the web API, the embeddable widget and the CLI."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from . import custom, engine, report
from .ai import explain_input, get_provider, interpret_query, narrate
from .config import list_sectors
from .engine import FX_COUNTRY
from .models import ASSUMPTION, KIND_BADGE

CURRENCIES = sorted({"USD", *FX_COUNTRY})


@lru_cache(maxsize=1)
def _geographies() -> dict:
    g = json.loads((Path(__file__).resolve().parents[1] / "data" / "geographies.json").read_text(encoding="utf-8"))
    return {"regions": g["regions"], "countries": g["countries"]}


def catalogue() -> dict:
    """Everything a UI needs to render its pickers."""
    return {
        "ai": get_provider().label(),
        "geographies": _geographies(),
        "currencies": CURRENCIES,
        "sectors": [{
            "id": s["id"], "name": s["name"], "naics": s.get("naics"), "geography": s["geography"]["name"],
            "description": (s.get("description") or "").strip(), "default_base_year": s.get("default_base_year", 2025),
            "segments": [{"id": k, "label": v["label"]} for k, v in (s.get("segments") or {}).items()],
        } for s in list_sectors().values()],
    }


@lru_cache(maxsize=32)
def _resolved(sector_id: str, segment: str | None, mode: str):
    os.environ["TAM_DATA_MODE"] = mode
    return engine.resolve(sector_id, segment)


@lru_cache(maxsize=1)
def industries() -> dict:
    """Full NAICS 2022 list (U.S. Census Bureau) + which industries have a sourced data pack."""
    data_dir = Path(__file__).resolve().parents[1] / "data"
    data = json.loads((data_dir / "naics_2022.json").read_text(encoding="utf-8"))
    aliases = json.loads((data_dir / "search_aliases.json").read_text(encoding="utf-8"))
    data["aliases"] = {k: v for k, v in aliases.items() if k != "note"}
    data["packs"] = {s["naics"]: s["id"] for s in list_sectors().values() if s.get("naics")}
    data["fields"] = custom.FIELDS
    return data


@lru_cache(maxsize=32)
def _resolved_custom(spec_json: str, base_year: int | None):
    return engine.resolve_cfg(custom.build(json.loads(spec_json), base_year), "custom")


def refresh() -> None:
    _resolved.cache_clear()


def _compute(req: dict):
    if req.get("custom"):
        res = _resolved_custom(json.dumps({**req["custom"], "approach": req.get("approach")}, sort_keys=True), req.get("base_year"))
        overrides = {k: float(v) for k, v in (req.get("overrides") or {}).items() if v is not None}
        return engine.compute(res, req.get("base_year"), overrides, display_currency=req["custom"].get("currency"), approach=req.get("approach")), res
    res = _resolved(req["sector"], req.get("segment"), req.get("mode") or os.environ.get("TAM_DATA_MODE", "live"))
    overrides = {k: float(v) for k, v in (req.get("overrides") or {}).items() if v is not None}
    return engine.compute(res, req.get("base_year"), overrides, display_currency=req.get("currency"), approach=req.get("approach")), res


def _funnel_out(r) -> dict | None:
    f = r.funnel
    if not f:
        return None
    money = lambda v: report.money(v, r.currency, r.fx)  # noqa: E731
    return {**{s: {**f[s], "display": {k: money(f[s][k]) for k in ("base", "low", "high")}} for s in ("sam", "som")},
            "sam_share": f["sam_share"], "som_share": f["som_share"], "tornado": f["tornado"]}


def size(req: dict) -> dict:
    """req: {sector, segment?, base_year?, currency?, mode?, overrides?{input: value}} -> full result dict."""
    r, res = _compute(req)
    nar = None if req.get("_skip_narrative") else narrate(r, get_provider())
    k = r.fx["rate"] if r.fx else 1.0
    flags = list(r.flags)
    if req.get("custom"):
        flags.append({"level": "warn", "msg": "Manual industry: all inputs are user-entered, none independently sourced."})
    return {
        "sector": r.sector["id"], "segment": r.segment, "base_year": r.base_year,
        "currency": r.fx["currency"] if r.fx else r.currency, "fx": r.fx,
        "tam": {"base": r.base, "low": r.low, "high": r.high, "gap_pct": r.gap_pct, "k": k,
                "display": {"base": report.money(r.base, r.currency, r.fx), "low": report.money(r.low, r.currency, r.fx),
                            "high": report.money(r.high, r.currency, r.fx)}},
        "methods": [{"id": m.id, "label": m.label, "explain": m.explain, "formula": m.formula,
                     "substituted": m.substituted, "value": m.value, "p10": m.p10, "p90": m.p90, "missing": m.missing,
                     "display": report.money(m.value, r.currency, r.fx), "tornado": m.tornado, "sens": m.sens} for m in r.methods.values()],
        "inputs": [{**ri.to_dict(), "display": report.fmt_value(ri),
                    "adjustable": (ri.kind == ASSUMPTION or ri.has_range) and ri.unit != "year",
                    "original": res.inputs[n].value if n in res.inputs else engine.funnel_inputs().get(n, ri).value}
                   for n, ri in r.inputs.items()],
        "kinds": KIND_BADGE, "flags": flags, "narrative": nar, "funnel": _funnel_out(r),
    }


def export(req: dict, fmt: str) -> tuple[str, str]:
    r, _ = _compute(req)
    text = narrate(r, get_provider())["text"]
    if fmt == "html":
        return report.to_html(r, text), "text/html"
    if fmt == "json":
        return report.to_json(r, text), "application/json"
    if fmt == "csv":
        return report.to_csv(r), "text/csv"
    raise ValueError(f"unknown format {fmt}")


def interpret(question: str) -> dict:
    return interpret_query(question, list_sectors(), get_provider())


def explain(req: dict, input_name: str) -> dict:
    r, _ = _compute(req)
    return explain_input(r.inputs[input_name], r.sector, get_provider())


def research(req: dict, input_name: str, context: str = "") -> dict:
    from .ai.research import research_input
    r, _ = _compute(req)
    return research_input(r.sector, r.inputs[input_name], r.base_year, get_provider(), context)


def chat(req: dict, question: str, history: list, mode: str = "faq") -> dict:
    """mode "faq": instant local retrieval (no LLM). mode "free": Gemini, grounded in the methodology + estimate."""
    from .ai.assistant import answer, answer_free
    res = None
    if req.get("sector") or req.get("custom"):
        try:
            res = size({**req, "_skip_narrative": True})
        except Exception:
            res = None
    return (answer_free if mode == "free" else answer)(question, history, res)


def faq(req: dict) -> list:
    from .ai.assistant import faq as _faq
    return _faq(bool(req.get("sector") or req.get("custom")))


def save_estimate(body: dict) -> dict:
    """Persist an analysis: what the user chose, what they changed, what AI research they applied, and the result."""
    from . import store
    from .ai.providers import Provider
    req = body["request"]
    res = size({**req, "_skip_narrative": True})
    r, _ = _compute(req)
    f = res.get("funnel")
    summary = {"sector": res["sector"], "base_year": res["base_year"], "currency": res["currency"],
               "tam": res["tam"]["display"], "sam": f["sam"]["display"] if f else None, "som": f["som"]["display"] if f else None,
               "methods": [{"label": m["label"], "display": m["display"]} for m in res["methods"]],
               "flags": [fl["msg"] for fl in res["flags"] if fl["level"] != "ok"]}
    try:   # offline report file next to the data (template summary: no AI call, so saving stays instant)
        html = report.to_html(r, narrate(r, Provider())["text"])
    except Exception:
        html = None
    rec = {"id": body.get("id"), "title": (body.get("title") or "").strip()[:140] or f"{r.sector['name']} ({res['base_year']})",
           "mode": body.get("mode"), "scope": body.get("scope"), "request": req, "overrides": req.get("overrides") or {},
           "findings": body.get("findings") or {}, "context": (body.get("context") or "")[:400], "summary": summary}
    return store.save(rec, html)
