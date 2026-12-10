"""Turn YAML input specs into ResolvedInputs (value + provenance) using connectors + transforms."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from .connectors.sources import REGISTRY
from .models import ASSUMPTION, DERIVED, ResolvedInput, SeriesData


def _fetch(source: dict) -> tuple[Optional[SeriesData], list[str]]:
    src = dict(source)
    conn = REGISTRY.get(src.pop("connector"))
    if conn is None:
        return None, [f"unknown connector in {source}"]
    return conn.get(**src)


def _year(date: str) -> int:
    return int(str(date)[:4])


def apply_transform(s: SeriesData, transform, warnings: list[str]) -> tuple[float, str]:
    """Return (value, human-readable calculation)."""
    obs = s.clean()
    if not obs:
        raise ValueError(f"{s.key} has no observations")
    if transform in (None, "latest", "value"):
        o = obs[-1]
        return o.value, f"{s.key} @ {o.date} = {o.value:,.6g}"
    if transform in ("latest_year", "year"):
        return float(_year(obs[-1].date)), f"year of latest observation in {s.key}"
    if isinstance(transform, dict):
        if "cagr" in transform:
            n = int(transform["cagr"])
            if len(obs) < n + 1:
                warnings.append(f"{s.key}: only {len(obs)} points for a {n}-yr CAGR")
                n = len(obs) - 1
            a, b = obs[-n - 1], obs[-1]
            v = (b.value / a.value) ** (1 / n) - 1
            return v, f"({b.value:,.0f} [{b.date[:4]}] / {a.value:,.0f} [{a.date[:4]}])^(1/{n}) - 1 = {v:.4f}"
        if "annualize" in transform:
            n = float(transform["annualize"])
            v = (1 + obs[-1].value) ** (1 / n) - 1
            return v, f"(1 + {obs[-1].value})^(1/{n:g}) - 1 = {v:.4f}"
        if "ratio" in transform:
            den, den_w = _fetch(transform["ratio"])
            warnings += den_w
            add = None
            if "add" in transform:
                add, add_w = _fetch(transform["add"])
                warnings += add_w
            if den is None or (transform.get("add") and add is None):
                raise ValueError("ratio denominator/addend unavailable")
            num_map = {o.date: o.value for o in obs}
            den_map = {o.date: o.value for o in den.clean()}
            add_map = {o.date: o.value for o in add.clean()} if add else None
            common = sorted(d for d in num_map if d in den_map and (add_map is None or d in add_map))
            n = int(transform.get("last_n", 4))
            if len(common) < n:
                warnings.append(f"{s.key}: only {len(common)} overlapping periods for ratio (wanted {n})")
            use = common[-n:]
            if not use:
                raise ValueError("no overlapping periods")
            num = sum(num_map[d] for d in use) + (sum(add_map[d] for d in use) if add_map else 0)
            dsum = sum(den_map[d] for d in use)
            v = num / dsum
            extra = f" + {add.key}" if add else ""
            return v, (f"sum({s.key}{extra}) / sum({den.key}) over {use[0]}..{use[-1]} "
                       f"({len(use)} periods) = {num:,.0f} / {dsum:,.0f} = {v:.4f}")
    raise ValueError(f"unknown transform {transform}")


def resolve_input(name: str, spec: dict) -> ResolvedInput:
    kind = spec["kind"]
    ri = ResolvedInput(name=name, label=spec.get("label", name), kind=kind, value=None,
                       unit=spec.get("unit", ""), rationale=(spec.get("rationale") or "").strip(),
                       proxy=bool(spec.get("proxy", False)))
    if kind == ASSUMPTION:
        ri.value, ri.low, ri.high = float(spec["value"]), float(spec["low"]), float(spec["high"])
        ri.origin, ri.retrieved_at = spec.get("origin", ""), spec.get("retrieved_at", "")
        ri.source_url, ri.source_title = spec.get("source_url", ""), spec.get("source_title", "")
        return ri

    series, warnings = _fetch(spec["source"])
    ri.warnings += warnings
    if series is None:
        ri.warnings.append(f"MISSING DATA: {ri.label}")
        return ri
    ri.source_title, ri.source_url = series.title, series.source_url
    ri.retrieved_at, ri.origin = series.retrieved_at, series.origin
    try:
        v, calc = apply_transform(series, spec.get("transform"), ri.warnings)
    except Exception as e:
        ri.warnings.append(f"MISSING DATA: {ri.label} ({e})")
        return ri
    scale = float(spec.get("scale", 1))
    ri.value = v * scale
    ri.calc = calc + (f" x {scale:g}" if scale != 1 else "")
    if series.snippet:
        ri.calc += f'  | source row: "{series.snippet}"'
    if kind == DERIVED and "uncertainty_abs" in spec:
        u = float(spec["uncertainty_abs"])
        ri.low, ri.high = ri.value - u, ri.value + u
    if series.origin == "snapshot":
        ri.warnings.append(f"{ri.label}: using offline snapshot dated {series.retrieved_at}")
    if ri.proxy:
        ri.warnings.append(f"PROXY: {ri.label}")
    return ri


def resolve_all(input_specs: dict) -> dict[str, ResolvedInput]:
    """Resolve inputs in parallel (each may make network calls); result order follows the spec order."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {n: pool.submit(resolve_input, n, s) for n, s in input_specs.items()}
        return {n: f.result() for n, f in futures.items()}
