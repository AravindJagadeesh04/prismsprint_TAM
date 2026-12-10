"""Load and validate sector YAML configs."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

from .formula import names_in
from .models import ASSUMPTION, DERIVED, SOURCED

SECTOR_DIR = Path(__file__).resolve().parents[1] / "sectors"
RESERVED = {"base_year"}


class ConfigError(ValueError):
    pass


def list_sectors() -> dict[str, dict]:
    out = {}
    for f in sorted(SECTOR_DIR.glob("*.yaml")):
        if f.name.startswith("_"):
            continue
        cfg = yaml.safe_load(f.read_text(encoding="utf-8"))
        out[cfg["id"]] = cfg
    return out


def load_sector(sector_id: str) -> dict:
    sectors = list_sectors()
    if sector_id not in sectors:
        raise ConfigError(f"Unknown sector '{sector_id}'. Available: {', '.join(sectors)}")
    return sectors[sector_id]


def inputs_for_segment(cfg: dict, segment: str | None) -> dict:
    inputs = copy.deepcopy(cfg.get("inputs", {}))
    segs = cfg.get("segments", {})
    if segs:
        segment = segment or next(iter(segs))
        if segment not in segs:
            raise ConfigError(f"Unknown segment '{segment}' for {cfg['id']}")
        inputs.update(copy.deepcopy(segs[segment].get("overrides", {})))
    return inputs


def validate(cfg: dict) -> list[str]:
    """Return a list of problems (empty = valid). Used by tests and CI."""
    errs = []
    for k in ("id", "name", "geography", "currency", "methods"):
        if k not in cfg:
            errs.append(f"missing key '{k}'")
    segs = list(cfg.get("segments", {}) or {None: None})
    for seg in segs:
        inputs = inputs_for_segment(cfg, seg)
        for name, spec in inputs.items():
            kind = spec.get("kind")
            if kind not in (SOURCED, DERIVED, ASSUMPTION):
                errs.append(f"{name}: invalid kind {kind}")
            if kind in (SOURCED, DERIVED) and "source" not in spec:
                errs.append(f"{name}: {kind} input needs a 'source'")
            if kind == ASSUMPTION:
                for k in ("value", "low", "high", "rationale"):
                    if k not in spec:
                        errs.append(f"{name}: assumption needs '{k}'")
                if all(k in spec for k in ("value", "low", "high")) and not spec["low"] <= spec["value"] <= spec["high"]:
                    errs.append(f"{name}: value must be within [low, high]")
        for mname, m in cfg.get("methods", {}).items():
            unknown = names_in(m["formula"]) - set(inputs) - RESERVED
            if unknown:
                errs.append(f"method {mname} (segment {seg}): unknown names {sorted(unknown)}")
    return errs
