"""Core data types. Every number in the tool is a ResolvedInput carrying its provenance."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

# Provenance kinds - shown to users as colour-coded badges.
SOURCED = "sourced"        # read directly from a public dataset (link + date)
DERIVED = "derived"        # computed in code from sourced data (formula shown)
ASSUMPTION = "assumption"  # analyst judgement, editable, has a low/high range
USER = "user"              # entered by the user in the UI (e.g. base year)

KIND_BADGE = {SOURCED: "🟢 Sourced", DERIVED: "🟡 Derived", ASSUMPTION: "🔴 Assumption", USER: "⚪ User input"}


@dataclass
class Observation:
    date: str
    value: Optional[float]


@dataclass
class SeriesData:
    """A time series (or single figure) returned by a connector."""
    key: str
    title: str
    publisher: str
    units: str
    source_url: str
    retrieved_at: str
    observations: list[Observation]
    origin: str = "live"            # "live" | "cache" | "snapshot"
    snippet: Optional[str] = None   # verbatim text for figures from published tables

    def clean(self) -> list[Observation]:
        return [o for o in self.observations if o.value is not None]


@dataclass
class ResolvedInput:
    name: str
    label: str
    kind: str
    value: Optional[float]
    unit: str = ""
    low: Optional[float] = None
    high: Optional[float] = None
    source_title: str = ""
    source_url: str = ""
    retrieved_at: str = ""
    origin: str = ""
    calc: str = ""              # how a derived value was computed
    rationale: str = ""         # why an assumption was chosen
    proxy: bool = False         # value stands in for an unavailable direct measure
    group: str = ""             # "sam" / "som" for funnel factors, empty for method inputs
    warnings: list[str] = field(default_factory=list)

    @property
    def missing(self) -> bool:
        return self.value is None

    @property
    def has_range(self) -> bool:
        return self.low is not None and self.high is not None and self.low != self.high

    def to_dict(self) -> dict:
        d = asdict(self)
        d["badge"] = KIND_BADGE.get(self.kind, self.kind)
        return d
