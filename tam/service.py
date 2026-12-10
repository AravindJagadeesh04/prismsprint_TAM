"""One JSON-in / JSON-out entry point shared by the web API, the embeddable widget and the CLI."""
from __future__ import annotations

import os
from functools import lru_cache

from . import engine, report
from .ai import explain_input, get_provider, interpret_query, narrate
from .config import list_sectors
from .models import ASSUMPTION, KIND_BADGE

CURRENCIES = ["USD", "INR", "GBP", "JPY", "CAD", "AUD"]


def catalogue() -> dict:
    """Everything a UI needs to render its pickers."""
    return {
        "ai": get_provider().label(),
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


def refresh() -> None:
    _resolved.cache_clear()


def _compute(req: dict):
    res = _resolved(req["sector"], req.get("segment"), req.get("mode") or os.environ.get("TAM_DATA_MODE", "live"))
    overrides = {k: float(v) for k, v in (req.get("overrides") or {}).items() if v is not None}
    return engine.compute(res, req.get("base_year"), overrides, display_currency=req.get("currency")), res


def size(req: dict) -> dict:
    """req: {sector, segment?, base_year?, currency?, mode?, overrides?{input: value}} -> full result dict."""
    r, res = _compute(req)
    nar = narrate(r, get_provider())
    k = r.fx["rate"] if r.fx else 1.0
    return {
        "sector": r.sector["id"], "segment": r.segment, "base_year": r.base_year,
        "currency": r.fx["currency"] if r.fx else r.currency, "fx": r.fx,
        "tam": {"base": r.base, "low": r.low, "high": r.high, "gap_pct": r.gap_pct, "k": k,
                "display": {"base": report.money(r.base, r.currency, r.fx), "low": report.money(r.low, r.currency, r.fx),
                            "high": report.money(r.high, r.currency, r.fx)}},
        "methods": [{"id": m.id, "label": m.label, "explain": m.explain, "formula": m.formula,
                     "substituted": m.substituted, "value": m.value, "p10": m.p10, "p90": m.p90, "missing": m.missing,
                     "display": report.money(m.value, r.currency, r.fx), "tornado": m.tornado} for m in r.methods.values()],
        "inputs": [{**ri.to_dict(), "display": report.fmt_value(ri),
                    "adjustable": ri.kind == ASSUMPTION or ri.has_range,
                    "original": res.inputs[n].value if n in res.inputs else ri.value}
                   for n, ri in r.inputs.items()],
        "kinds": KIND_BADGE, "flags": r.flags, "narrative": nar,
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
