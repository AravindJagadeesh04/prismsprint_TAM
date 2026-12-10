"""Connector base: live fetch -> on-disk cache -> bundled snapshot, in that order.

The app never silently invents data: if all three fail the input is marked MISSING
and the UI flags it.
"""
from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path
from typing import Optional

import requests

from ..models import Observation, SeriesData

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_PATH = ROOT / "data" / "snapshot.json"
CACHE_DIR = Path(os.environ.get("TAM_CACHE_DIR", ROOT / "data" / "cache"))
CACHE_TTL_SECONDS = int(os.environ.get("TAM_CACHE_TTL", 7 * 24 * 3600))
HTTP_TIMEOUT = float(os.environ.get("TAM_HTTP_TIMEOUT", 6))
LIVE_PAUSE_SECONDS = 300   # after a connection failure, skip live calls for a while instead of waiting on every input
USER_AGENT = "PrismTAMSizer/0.1 (hackathon prototype; public data only)"

_snapshot_cache: Optional[dict] = None
_live_paused_until: dict[str, float] = {}   # per connector


def data_mode() -> str:
    """'live' (default): try the API first. 'offline': snapshot/cache only."""
    return os.environ.get("TAM_DATA_MODE", "live").lower()


def load_snapshot() -> dict:
    global _snapshot_cache
    if _snapshot_cache is None:
        _snapshot_cache = json.loads(SNAPSHOT_PATH.read_text()) if SNAPSHOT_PATH.exists() else {}
    return _snapshot_cache


def series_from_dict(key: str, d: dict, origin: str) -> SeriesData:
    if "observations" in d:
        obs = [Observation(str(a), None if b is None else float(b)) for a, b in d["observations"]]
    else:  # single published figure
        obs = [Observation(str(d.get("year", "")), float(d["value"]))]
    return SeriesData(
        key=key, title=d.get("title", key), publisher=d.get("publisher", ""), units=d.get("units", ""),
        source_url=d.get("source_url", ""), retrieved_at=d.get("retrieved_at", ""),
        observations=obs, origin=origin, snippet=d.get("snippet"),
    )


def series_to_dict(s: SeriesData) -> dict:
    return {
        "title": s.title, "publisher": s.publisher, "units": s.units, "source_url": s.source_url,
        "retrieved_at": s.retrieved_at, "observations": [[o.date, o.value] for o in s.observations],
    }


class Connector:
    name = "base"

    def key(self, **params) -> str:  # pragma: no cover - overridden
        raise NotImplementedError

    def fetch_live(self, **params) -> SeriesData:  # pragma: no cover - overridden
        raise NotImplementedError

    # ---- shared plumbing -------------------------------------------------
    def _cache_file(self, key: str) -> Path:
        return CACHE_DIR / (key.replace(":", "__").replace("/", "_") + ".json")

    def _read_cache(self, key: str) -> Optional[SeriesData]:
        f = self._cache_file(key)
        if f.exists() and time.time() - f.stat().st_mtime < CACHE_TTL_SECONDS:
            return series_from_dict(key, json.loads(f.read_text()), "cache")
        return None

    def _write_cache(self, s: SeriesData) -> None:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            self._cache_file(s.key).write_text(json.dumps(series_to_dict(s)))
        except OSError:
            pass

    def get(self, **params) -> tuple[Optional[SeriesData], list[str]]:
        """Return (series, warnings). Never raises for network problems."""
        key = self.key(**params)
        warnings: list[str] = []
        if data_mode() != "offline":
            cached = self._read_cache(key)
            if cached:
                return cached, warnings
            try:
                if time.time() < _live_paused_until.get(type(self).__name__, 0):
                    raise ConnectionError("live source paused after a recent connection failure")
                s = self.fetch_live(**params)
                self._write_cache(s)
                return s, warnings
            except Exception as e:  # network, auth, parse
                if isinstance(e, (requests.ConnectionError, requests.Timeout)):
                    _live_paused_until[type(self).__name__] = time.time() + LIVE_PAUSE_SECONDS
                warnings.append(f"Live fetch failed for {key} ({type(e).__name__}: {str(e)[:120]}); using offline snapshot.")
        snap = load_snapshot().get(key)
        if snap:
            return series_from_dict(key, snap, "snapshot"), warnings
        warnings.append(f"No data available for {key} (live and snapshot both unavailable).")
        return None, warnings


def http_get(url: str, params: Optional[dict] = None) -> requests.Response:
    r = requests.get(url, params=params, timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return r


def today() -> str:
    return date.today().isoformat()
