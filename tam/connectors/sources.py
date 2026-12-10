"""Free, no-paywall public data connectors.

| Connector  | Key needed?                 | What it gives                                     |
|------------|-----------------------------|---------------------------------------------------|
| fred       | No (CSV endpoint)           | Census SAS/QSS industry revenue, CPI, BLS series   |
| worldbank  | No                          | GDP, population, FX rates for ~200 countries       |
| census     | Free key (CENSUS_API_KEY)   | County Business Patterns: establishments, payroll  |
| static     | n/a                         | Figures from published tables (EIA CBECS, etc.)    |
"""
from __future__ import annotations

import csv
import io
import os

from ..models import Observation, SeriesData
from .base import Connector, http_get, load_snapshot, series_from_dict, today


class FredConnector(Connector):
    """FRED public CSV download - no API key required."""
    name = "fred"
    BASE = "https://fred.stlouisfed.org/graph/fredgraph.csv"

    def key(self, series: str, **_) -> str:
        return f"fred:{series}"

    def fetch_live(self, series: str, **_) -> SeriesData:
        r = http_get(self.BASE, params={"id": series})
        rows = list(csv.reader(io.StringIO(r.text)))
        if not rows or len(rows[0]) < 2:
            raise ValueError("unexpected FRED CSV format")
        obs = []
        for d, v in rows[1:]:
            v = v.strip()
            obs.append(Observation(d, None if v in ("", ".") else float(v)))
        snap = load_snapshot().get(self.key(series=series), {})
        return SeriesData(
            key=self.key(series=series), title=snap.get("title", series),
            publisher=snap.get("publisher", "FRED, Federal Reserve Bank of St. Louis"),
            units=snap.get("units", ""), source_url=f"https://fred.stlouisfed.org/series/{series}",
            retrieved_at=today(), observations=obs, origin="live",
        )


class WorldBankConnector(Connector):
    """World Bank Indicators API v2 - no key required."""
    name = "worldbank"
    BASE = "https://api.worldbank.org/v2/country/{country}/indicator/{indicator}"

    def key(self, country: str, indicator: str, **_) -> str:
        return f"worldbank:{country}:{indicator}"

    def fetch_live(self, country: str, indicator: str, **_) -> SeriesData:
        url = self.BASE.format(country=country, indicator=indicator)
        data = http_get(url, params={"format": "json", "per_page": 100, "mrv": 15}).json()
        if not isinstance(data, list) or len(data) < 2 or not data[1]:
            raise ValueError(f"no World Bank data for {country}/{indicator}")
        rows = data[1]
        obs = sorted((Observation(r["date"], r["value"]) for r in rows), key=lambda o: o.date)
        return SeriesData(
            key=self.key(country=country, indicator=indicator),
            title=f'{rows[0]["indicator"]["value"]} - {rows[0]["country"]["value"]}',
            publisher="World Bank WDI", units="", source_url=url + "?format=json",
            retrieved_at=today(), observations=obs, origin="live",
        )


class CensusCBPConnector(Connector):
    """Census County Business Patterns. Free key: https://api.census.gov/data/key_signup.html"""
    name = "census"
    BASE = "https://api.census.gov/data/{year}/cbp"

    def key(self, year: int, naics: str, var: str = "ESTAB", geo: str = "us:*", **_) -> str:
        return f"census:cbp:{year}:{naics}:{var}:{geo}"

    def fetch_live(self, year: int, naics: str, var: str = "ESTAB", geo: str = "us:*", **_) -> SeriesData:
        api_key = os.environ.get("CENSUS_API_KEY")
        if not api_key:
            raise RuntimeError("CENSUS_API_KEY not set (free signup)")
        url = self.BASE.format(year=year)
        params = {"get": f"NAICS2017_LABEL,{var}", "for": geo, "NAICS2017": naics, "key": api_key}
        rows = http_get(url, params=params).json()
        header, first = rows[0], rows[1]
        val = float(first[header.index(var)])
        label = first[header.index("NAICS2017_LABEL")]
        return SeriesData(
            key=self.key(year=year, naics=naics, var=var, geo=geo),
            title=f"CBP {year} {var} - {label} ({naics})", publisher="U.S. Census Bureau, County Business Patterns",
            units=var, source_url=f"{url}?get=NAICS2017_LABEL,{var}&for={geo}&NAICS2017={naics}",
            retrieved_at=today(), observations=[Observation(str(year), val)], origin="live",
        )


class StaticConnector(Connector):
    """Figures from published tables that have no API (e.g. EIA CBECS). Kept in the snapshot
    with the verbatim table row so the number can be re-checked against the page."""
    name = "static"

    def key(self, id: str, **_) -> str:
        return f"static:{id}"

    def fetch_live(self, id: str, **_) -> SeriesData:
        snap = load_snapshot().get(self.key(id=id))
        if not snap:
            raise KeyError(id)
        return series_from_dict(self.key(id=id), snap, "snapshot")

    def get(self, **params):
        s = self.fetch_live(**params) if load_snapshot().get(self.key(**params)) else None
        return s, ([] if s else [f"Static figure {params.get('id')} not found in snapshot."])


REGISTRY: dict[str, Connector] = {
    c.name: c for c in (FredConnector(), WorldBankConnector(), CensusCBPConnector(), StaticConnector())
}
