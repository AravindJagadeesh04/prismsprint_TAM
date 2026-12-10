"""Deterministic sizing engine: methods, triangulation, Monte Carlo range, tornado sensitivity.

Two steps so the UI is instant:
  1. resolve(sector, segment)        -> fetches data once (network / cache / snapshot)
  2. compute(resolved, base_year, overrides) -> pure arithmetic, milliseconds
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from .config import inputs_for_segment, load_sector
from .connectors.sources import REGISTRY
from .formula import FormulaError, evaluate, evaluate_vec, names_in, substitute
from .models import ASSUMPTION, USER, ResolvedInput
from .resolve import resolve_all

GAP_FLAG = 0.25          # flag if methods disagree by more than 25% of their mean
EXTRAPOLATION_FLAG = 3   # flag if data is rolled forward more than N years
N_SIMS = 20_000
SEED = 42                # fixed seed: same inputs give the same range every time


@dataclass
class Resolved:
    sector: dict
    segment: Optional[str]
    inputs: dict[str, ResolvedInput]


@dataclass
class MethodResult:
    id: str
    label: str
    formula: str
    explain: str
    value: Optional[float]
    substituted: str
    missing: list[str]
    p10: Optional[float] = None
    p50: Optional[float] = None
    p90: Optional[float] = None
    tornado: list[dict] = field(default_factory=list)


@dataclass
class Result:
    sector: dict
    segment: Optional[str]
    base_year: int
    currency: str
    inputs: dict[str, ResolvedInput]
    methods: dict[str, MethodResult]
    base: Optional[float]
    low: Optional[float]
    high: Optional[float]
    gap_pct: Optional[float]
    flags: list[dict]
    fx: Optional[dict] = None


def resolve(sector_id: str, segment: Optional[str] = None) -> Resolved:
    return resolve_cfg(load_sector(sector_id), segment)


def resolve_cfg(cfg: dict, segment: Optional[str] = None) -> Resolved:
    if segment is None and cfg.get("segments"):
        segment = next(iter(cfg["segments"]))
    return Resolved(cfg, segment, resolve_all(inputs_for_segment(cfg, segment)))


def _apply_overrides(inputs: dict[str, ResolvedInput], overrides: dict) -> dict[str, ResolvedInput]:
    out = copy.deepcopy(inputs)
    for name, val in (overrides or {}).items():
        if name in out and val is not None:
            ri = out[name]
            if abs(float(val) - (ri.value or 0)) > 1e-12:
                ri.warnings.append(f"Edited by user: {ri.label} {ri.value:,.6g} -> {float(val):,.6g}")
                ri.value = float(val)
                if ri.has_range:
                    ri.low, ri.high = min(ri.low, ri.value), max(ri.high, ri.value)
    return out


def _simulate(formula: str, env: dict, inputs: dict[str, ResolvedInput], n: int, rng) -> np.ndarray:
    senv = dict(env)
    for name in sorted(names_in(formula)):  # sorted: RNG draw order must not depend on set/hash order
        ri = inputs.get(name)
        if ri is not None and ri.has_range and ri.value is not None:
            lo, hi = min(ri.low, ri.value), max(ri.high, ri.value)
            senv[name] = rng.triangular(lo, ri.value, hi, n) if hi > lo else np.full(n, ri.value)
    return np.broadcast_to(evaluate_vec(formula, senv), (n,)).astype(float)


def _tornado(formula: str, env: dict, inputs: dict[str, ResolvedInput], base: float) -> list[dict]:
    rows = []
    for name in names_in(formula):
        ri = inputs.get(name)
        if ri is None or not ri.has_range:
            continue
        lo_v = evaluate(formula, {**env, name: ri.low})
        hi_v = evaluate(formula, {**env, name: ri.high})
        rows.append({"input": name, "label": ri.label, "low_input": ri.low, "high_input": ri.high,
                     "tam_at_low": lo_v, "tam_at_high": hi_v, "swing": abs(hi_v - lo_v),
                     "swing_pct": abs(hi_v - lo_v) / base if base else None})
    return sorted(rows, key=lambda r: r["swing"], reverse=True)


def compute(res: Resolved, base_year: Optional[int] = None, overrides: Optional[dict] = None,
            n_sims: int = N_SIMS, display_currency: Optional[str] = None) -> Result:
    cfg = res.sector
    base_year = int(base_year or cfg.get("default_base_year", 2025))
    inputs = _apply_overrides(res.inputs, overrides or {})
    inputs["base_year"] = ResolvedInput("base_year", "Base year", USER, float(base_year), unit="year")
    env = {k: v.value for k, v in inputs.items()}
    rng = np.random.default_rng(SEED)
    flags: list[dict] = []

    methods: dict[str, MethodResult] = {}
    samples = []
    for mid, m in cfg["methods"].items():
        f = m["formula"]
        missing = sorted(n for n in names_in(f) if env.get(n) is None)
        mr = MethodResult(mid, m.get("label", mid), f, (m.get("explain") or "").strip(),
                          None, substitute(f, env), missing)
        if not missing:
            try:
                mr.value = evaluate(f, env)
                sim = _simulate(f, env, inputs, n_sims, rng)
                mr.p10, mr.p50, mr.p90 = (float(x) for x in np.percentile(sim, [10, 50, 90]))
                mr.tornado = _tornado(f, env, inputs, mr.value)
                samples.append(sim)
            except (FormulaError, ZeroDivisionError, OverflowError) as e:
                flags.append({"level": "error", "msg": f"{mr.label}: calculation failed ({e})"})
        else:
            flags.append({"level": "error", "msg": f"{mr.label}: cannot compute, missing {', '.join(missing)}"})
        methods[mid] = mr

    vals = [m.value for m in methods.values() if m.value is not None]
    base = float(np.mean(vals)) if vals else None
    low = high = gap = None
    if samples:
        # Blended range = equal-weight mixture of the methods' simulated distributions.
        pooled = np.concatenate(samples)
        low, high = (float(x) for x in np.percentile(pooled, [10, 90]))
    if len(vals) >= 2 and base:
        gap = (max(vals) - min(vals)) / base
        level = "warn" if gap > GAP_FLAG else "ok"
        flags.append({"level": level, "msg": f"Methods differ by {gap:.0%} of their mean "
                      + ("(over 25%: review the key assumptions)" if level == "warn" else "(good agreement)")})

    # data-quality flags
    snapshot_inputs = []
    for ri in inputs.values():
        if ri.origin == "snapshot":
            snapshot_inputs.append(ri.label)
        for w in ri.warnings:
            if "offline snapshot" in w:
                continue
            lvl = "error" if w.startswith("MISSING") else ("info" if w.startswith("Edited") else "warn")
            flags.append({"level": lvl, "msg": w})
    if snapshot_inputs:
        flags.append({"level": "info", "msg": f"{len(snapshot_inputs)} inputs come from the bundled offline snapshot, "
                      "not a live API call. Each still shows its source link and retrieval date."})
    n_assump = sum(1 for ri in inputs.values() if ri.kind == ASSUMPTION)
    if n_assump:
        flags.append({"level": "info", "msg": f"{n_assump} inputs are analyst assumptions (red); see the sensitivity view."})
    for yname in ("industry_revenue_year", "floorspace_year"):
        y = env.get(yname)
        if y and base_year - y > EXTRAPOLATION_FLAG:
            flags.append({"level": "warn", "msg": f"{inputs[yname].label} is {int(y)}; rolled forward "
                          f"{base_year - int(y)} years to {base_year}. Uncertainty grows with distance."})

    fx = None
    if display_currency and display_currency != cfg.get("currency", "USD"):
        fx = fx_rate(display_currency)
        if fx is None:
            flags.append({"level": "warn", "msg": f"No FX rate for {display_currency}; showing {cfg['currency']}"})

    # de-duplicate flags, keep order
    seen, uniq = set(), []
    for fl in flags:
        if fl["msg"] not in seen:
            seen.add(fl["msg"])
            uniq.append(fl)

    return Result(cfg, res.segment, base_year, cfg.get("currency", "USD"), inputs, methods,
                  base, low, high, gap, uniq, fx)


FX_COUNTRY = {"INR": "IND", "GBP": "GBR", "JPY": "JPN", "CNY": "CHN", "CAD": "CAN", "AUD": "AUS", "BRL": "BRA", "EUR": "EMU",
              "SGD": "SGP", "AED": "ARE", "CHF": "CHE", "ZAR": "ZAF", "KRW": "KOR", "MXN": "MEX", "SAR": "SAU", "IDR": "IDN"}


def fx_rate(currency: str) -> Optional[dict]:
    """Local currency per USD from World Bank (official rate, annual average)."""
    country = FX_COUNTRY.get(currency)
    if not country:
        return None
    s, warns = REGISTRY["worldbank"].get(country=country, indicator="PA.NUS.FCRF")
    if not s or not s.clean():
        return None
    o = s.clean()[-1]
    return {"currency": currency, "rate": o.value, "year": o.date, "source_url": s.source_url,
            "retrieved_at": s.retrieved_at, "origin": s.origin, "title": s.title}


def run(sector_id: str, segment: Optional[str] = None, base_year: Optional[int] = None,
        overrides: Optional[dict] = None, display_currency: Optional[str] = None) -> Result:
    return compute(resolve(sector_id, segment), base_year, overrides, display_currency=display_currency)
