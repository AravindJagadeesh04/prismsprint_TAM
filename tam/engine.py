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
    sens: dict = field(default_factory=dict)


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
    funnel: Optional[dict] = None


def resolve(sector_id: str, segment: Optional[str] = None) -> Resolved:
    return resolve_cfg(load_sector(sector_id), segment)


def resolve_cfg(cfg: dict, segment: Optional[str] = None) -> Resolved:
    if segment is None and cfg.get("segments"):
        segment = next(iter(cfg["segments"]))
    return Resolved(cfg, segment, resolve_all(inputs_for_segment(cfg, segment)))


# TAM -> SAM -> SOM. Placeholder shares the user replaces with their own coverage and win rate.
_PH = "Placeholder, not a market fact. Replace it with your own figure: {}"
FUNNEL = [  # name, label, stage, value, low, high, guidance
    ("geo_reach", "Share of the TAM in places you can serve", "sam", 0.60, 0.30, 0.90,
     "the share of demand in regions where you can sell and support today."),
    ("segment_fit", "Share of the TAM in customer types your offer fits", "sam", 0.70, 0.40, 0.90,
     "the share of buyers whose size, industry and needs match what you offer."),
    ("service_scope", "Share of their spend that falls within your service lines", "sam", 0.75, 0.40, 1.00,
     "of what customers spend in this category, the part covered by the services you actually offer."),
    ("channel_reach", "Share of those customers your channels can reach", "sam", 0.80, 0.50, 0.95,
     "the share you can reach through your sales team, partners and distribution."),
    ("win_rate", "Share of the SAM you can win", "som", 0.25, 0.10, 0.40,
     "your historical win rate: deals won divided by qualified opportunities."),
    ("ramp", "Share of that win rate you reach by your target year (year 3 to 5)", "som", 0.60, 0.30, 1.00,
     "how far along you expect to be by the year you are sizing: new entrants rarely reach a steady win rate immediately."),
    ("capacity", "Share of won demand you can actually deliver", "som", 0.80, 0.50, 1.00,
     "the share your team and operations can serve in the short to medium term."),
]


def funnel_inputs() -> dict[str, ResolvedInput]:
    return {n: ResolvedInput(n, label, ASSUMPTION, v, unit="share", low=lo, high=hi, rationale=_PH.format(g),
                             origin="default", group=stage) for n, label, stage, v, lo, hi, g in FUNNEL}


def _funnel(tam_base: float, pooled: np.ndarray, inputs: dict[str, ResolvedInput]) -> dict:
    """SAM = TAM x geo x segment x channel; SOM = SAM x win rate x capacity. Range by Monte Carlo on top of the TAM draws."""
    rng = np.random.default_rng(SEED + 1)
    n = len(pooled)

    def draw(name):
        ri = inputs[name]
        lo, hi = min(ri.low, ri.value), max(ri.high, ri.value)
        return rng.triangular(lo, ri.value, hi, n) if hi > lo else np.full(n, ri.value)

    sam_f = [f[0] for f in FUNNEL if f[2] == "sam"]
    som_f = [f[0] for f in FUNNEL if f[2] == "som"]
    sam_s, k_sam = pooled.copy(), 1.0
    for f in sam_f:
        sam_s, k_sam = sam_s * draw(f), k_sam * inputs[f].value
    som_s, k_som = sam_s.copy(), 1.0
    for f in som_f:
        som_s, k_som = som_s * draw(f), k_som * inputs[f].value
    sam_base, som_base = tam_base * k_sam, tam_base * k_sam * k_som
    def band(base, s):
        lo, hi = np.percentile(s, [10, 90])
        return {"base": base, "low": float(lo), "high": float(hi)}

    out = {"sam": band(sam_base, sam_s), "som": band(som_base, som_s),
           "sam_share": k_sam, "som_share": k_sam * k_som, "tornado": []}
    for f in sam_f + som_f:   # one-at-a-time swing on the SOM
        ri = inputs[f]
        lo_v, hi_v = som_base * min(ri.low, ri.value) / ri.value, som_base * max(ri.high, ri.value) / ri.value
        out["tornado"].append({"input": f, "label": ri.label, "tam_at_low": lo_v, "tam_at_high": hi_v, "swing": hi_v - lo_v,
                               "swing_pct": (hi_v - lo_v) / som_base if som_base else None})
    out["tornado"].sort(key=lambda t: t["swing"], reverse=True)
    return out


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


SENS_STEPS = (-0.20, -0.10, 0.0, 0.10, 0.20)


def _vary(ri: ResolvedInput, step: float) -> float:
    v = ri.value * (1 + step)
    return min(v, 1.0) if ri.unit == "share" else v      # a share cannot exceed 100%


def _sens(formula: str, env: dict, inputs: dict[str, ResolvedInput], tornado: list[dict]) -> dict:
    """What-if tables. One row per input: the method result when that input alone is changed by -20%..+20%.
    Plus a two-way grid for the two most influential inputs."""
    rows = []
    for t in tornado:
        ri = inputs[t["input"]]
        vals = [_vary(ri, s) for s in SENS_STEPS]
        rows.append({"input": t["input"], "label": ri.label, "unit": ri.unit, "inputs": vals,
                     "results": [evaluate(formula, {**env, t["input"]: v}) for v in vals]})
    grid = None
    if len(tornado) >= 2:
        a, b = inputs[tornado[0]["input"]], inputs[tornado[1]["input"]]
        av, bv = [_vary(a, s) for s in SENS_STEPS], [_vary(b, s) for s in SENS_STEPS]
        grid = {"x": {"input": a.name, "label": a.label, "unit": a.unit, "values": av},
                "y": {"input": b.name, "label": b.label, "unit": b.unit, "values": bv},
                "results": [[evaluate(formula, {**env, a.name: x, b.name: y}) for x in av] for y in bv]}
    return {"steps": list(SENS_STEPS), "rows": rows, "grid": grid}


def compute(res: Resolved, base_year: Optional[int] = None, overrides: Optional[dict] = None,
            n_sims: int = N_SIMS, display_currency: Optional[str] = None, approach: Optional[str] = None) -> Result:
    """approach: None/"both" = triangulate every method; or one method id ("top_down" / "bottom_up") to size with that alone."""
    cfg = res.sector
    base_year = int(base_year or cfg.get("default_base_year", 2025))
    inputs = _apply_overrides({**res.inputs, **funnel_inputs()}, overrides or {})
    inputs["base_year"] = ResolvedInput("base_year", "Base year", USER, float(base_year), unit="year")
    env = {k: v.value for k, v in inputs.items()}
    rng = np.random.default_rng(SEED)
    flags: list[dict] = []

    methods: dict[str, MethodResult] = {}
    samples = []
    only = approach if approach in ("top_down", "bottom_up") and approach in cfg["methods"] else None
    for mid, m in cfg["methods"].items():
        if only and mid != only:
            continue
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
                mr.sens = _sens(f, env, inputs, mr.tornado)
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

    if only and base:
        flags.append({"level": "info", "msg": f"Sized with the {only.replace('_', '-')} method only, so there is no second method to cross-check it. "
                      "Use both methods when you have the information."})
    fun = None
    if samples and base:
        fun = _funnel(base, np.concatenate(samples), inputs)
        if not any(g[0] in (overrides or {}) for g in FUNNEL):
            flags.append({"level": "warn", "msg": "SAM and SOM use placeholder shares. Set your own coverage and win rate."})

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
                  base, low, high, gap, uniq, fx, fun)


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
