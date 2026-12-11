"""Manual industries: build a sector config on the fly from user-entered inputs.

Every value is labelled as user-entered (assumption with a range), so nothing here is presented as sourced data.
The same engine, Monte Carlo and sensitivity then run on it.
"""
from __future__ import annotations

import re
from datetime import date

# kind: how the UI collects it ("pct" = typed as a percent, stored as a fraction)
FIELDS = [
    {"name": "market_revenue", "method": "top_down", "label": "Industry revenue", "kind": "money", "unit": "currency",
     "hint": "Revenue earned by the PROVIDERS of this service (what sellers take in), not the revenue of the industries that buy it"},
    {"name": "revenue_year", "method": "top_down", "label": "Year of that revenue figure", "kind": "year", "unit": "year",
     "hint": "The year the figure above refers to"},
    {"name": "market_growth", "method": "top_down", "label": "Industry growth per year", "kind": "pct", "unit": "%/yr",
     "hint": "Used to roll the revenue forward to the base year"},
    {"name": "segment_share", "method": "top_down", "label": "Share of revenue from your target customers", "kind": "pct",
     "unit": "share", "hint": "Portion of provider revenue that comes from your chosen customers. Use the SAME customer definition as 'Number of target customers'"},
    {"name": "customers", "method": "bottom_up", "label": "Number of target customers", "kind": "count", "unit": "customers",
     "hint": "Businesses, sites or households in the segment, in the base year. Use the SAME customer definition as the share above"},
    {"name": "adoption_share", "method": "bottom_up", "label": "Share that buy this service externally", "kind": "pct",
     "unit": "share", "hint": "Customers who pay an outside provider, not in-house. Spend below is then counted for these buyers only"},
    {"name": "annual_spend", "method": "bottom_up", "label": "Annual spend per customer", "kind": "money",
     "unit": "currency/customer/yr", "hint": "What a typical BUYING customer pays outside providers per year (external spend only, excluding in-house cost). This is already per buyer, so it is not shrunk again by the share above"},
]

METHODS = {
    "top_down": {
        "label": "Top-down (supply side) - industry revenue x segment share",
        "formula": "market_revenue * (1 + market_growth) ** (base_year - revenue_year) * segment_share",
        "explain": "Start with what the industry earns, grow it to the base year, and keep your target customers' share.",
    },
    "bottom_up": {
        "label": "Bottom-up (demand side) - customers x adoption x spend",
        "formula": "customers * adoption_share * annual_spend",
        "explain": "Start with how many target customers exist, keep those who buy externally, and multiply by their spend.",
    },
}


class CustomError(ValueError):
    pass


def _range(f: dict, v: float, lo, hi) -> tuple[float, float]:
    if f["kind"] == "year":
        return v, v
    if lo is None or hi is None:
        if f["name"] == "market_growth":
            lo, hi = v - 0.02, v + 0.02
        else:
            lo, hi = v * 0.8, v * 1.2
        if f["unit"] == "share":
            hi = min(hi, 1.0)
    return min(lo, v), max(hi, v)


def build(spec: dict, base_year: int | None = None) -> dict:
    """spec: {name, naics?, geography, segment, currency, inputs: {field: {value, low?, high?, basis?}}}"""
    name = (spec.get("name") or "").strip()
    if not name:
        raise CustomError("Industry name is required")
    cur = spec.get("currency") or "USD"
    today = date.today().isoformat()
    inputs, entered = {}, spec.get("inputs") or {}
    only = spec.get("approach") if spec.get("approach") in ("top_down", "bottom_up") else None
    for f in FIELDS:
        if only and f["method"] != only:       # single-approach estimate: the other method's inputs are not needed
            continue
        raw = entered.get(f["name"]) or {}
        if raw.get("value") in (None, ""):
            raise CustomError(f"Missing value: {f['label']}")
        v = float(raw["value"])
        if f["unit"] == "share" and not 0 <= v <= 1:
            raise CustomError(f"{f['label']} must be between 0% and 100%")
        lo = None if raw.get("low") in (None, "") else float(raw["low"])
        hi = None if raw.get("high") in (None, "") else float(raw["high"])
        lo, hi = _range(f, v, lo, hi)
        basis = (raw.get("basis") or "").strip()
        unit = cur if f["unit"] == "currency" else f["unit"].replace("currency", cur)
        spec_i = {"label": f["label"], "kind": "assumption", "value": v, "low": lo, "high": hi, "unit": unit,
                  "rationale": basis or "Entered by the user; no basis given.", "origin": "user", "retrieved_at": today}
        if re.match(r"^https?://\S+$", basis):
            spec_i["source_url"], spec_i["source_title"] = basis, "Link provided by user"
        inputs[f["name"]] = spec_i
    return {
        "id": "custom", "name": name, "naics": (spec.get("naics") or "").strip() or None,
        "geography": {"code": "", "name": (spec.get("geography") or "Not specified").strip()},
        "currency": cur, "default_base_year": base_year or date.today().year - 1,
        "description": "User-defined industry. All inputs were entered by the user.",
        "segments": {"custom": {"label": (spec.get("segment") or "All customers").strip(), "overrides": {}}},
        "inputs": inputs, "methods": {only: METHODS[only]} if only else METHODS,
    }
