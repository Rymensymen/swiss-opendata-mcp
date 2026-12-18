"""Pydantic models of the tool answers (the structured output of each tool)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

UNIT = "Rp./kWh excl. VAT"

Component = Literal["total", "grid", "metering", "grid_incl_metering", "energy", "charges", "grid_surcharge"]
COMPONENTS: tuple[str, ...] = (
    "total",
    "grid",
    "metering",
    "grid_incl_metering",
    "energy",
    "charges",
    "grid_surcharge",
)


class Operator(BaseModel):
    id: int = Field(description="ElCom operator id")
    name: str
    uid: str | None = Field(default=None, description="Swiss business identification number (UID)")


class Municipality(BaseModel):
    bfs: int = Field(description="BFS municipality number")
    name: str
    canton: str | None = Field(default=None, description="Canton abbreviation, e.g. BE")


class Components(BaseModel):
    """Tariff components in Rp./kWh excl. VAT, rounded to 2 decimals like the ElCom website."""

    total: float = Field(description="Total (ElCom: Total)")
    grid: float = Field(description="Grid usage (ElCom: Netznutzung). Includes metering before 2026.")
    metering: float | None = Field(
        default=None, description="Metering (ElCom: Messtarif); reported separately only from 2026 on"
    )
    grid_incl_metering: float = Field(
        description="Grid usage plus metering: comparable across the 2026 break (equals grid before 2026)"
    )
    energy: float = Field(description="Energy (ElCom: Energie)")
    charges: float = Field(description="Charges to the community (ElCom: Abgaben an das Gemeinwesen)")
    grid_surcharge: float = Field(description="Grid surcharge under Art. 35 EnG (ElCom: Netzzuschlag)")


class Change(BaseModel):
    component: str
    from_year: int
    to_year: int
    from_value: float
    to_value: float
    abs_rp: float = Field(description="Change in Rp./kWh")
    pct: float | None = Field(description="Change in percent, 1 decimal")


class TariffYear(Components):
    year: int
    grid_tariff_name: str | None = None
    energy_tariff_name: str | None = None


class OperatorSeries(BaseModel):
    operator: Operator
    years: list[TariffYear]
    changes: list[Change] = Field(description="First to last year of this series")


class TariffHistory(BaseModel):
    municipality: Municipality
    category: str
    product: str
    unit: str = UNIT
    from_year: int
    to_year: int
    series: list[OperatorSeries] = Field(description="One series per grid operator; never just the first one")
    notes: list[str] = Field(default_factory=list)
    source: str
    data_as_of: str | None = None


class MedianYear(BaseModel):
    year: int
    total: float
    grid: float | None = None
    metering: float | None = None
    energy: float | None = None
    charges: float | None = None
    grid_surcharge: float | None = None


class MedianSeries(BaseModel):
    scope: str = Field(description="CH or a canton abbreviation")
    category: str
    product: str
    unit: str = UNIT
    years: list[MedianYear]
    changes: list[Change]
    peak: MedianYear | None = Field(default=None, description="Year with the highest total median")
    notes: list[str] = Field(default_factory=list)
    source: str
    data_as_of: str | None = None


class ComparisonRow(BaseModel):
    municipality: Municipality
    operator: Operator
    value: float = Field(description="Value of the requested component")
    total: float
    rank_ch: int = Field(description="Rank among all municipality-operator rows in Switzerland, 1 = cheapest")
    rank_canton: int | None = Field(default=None, description="Rank within the canton, 1 = cheapest")
    canton_rows: int | None = None
    canton_median: float | None = Field(default=None, description="ElCom median of the canton, same component")


class Comparison(BaseModel):
    year: int
    category: str
    product: str
    component: str
    unit: str = UNIT
    rows: list[ComparisonRow]
    ch_rows: int = Field(description="Number of municipality-operator rows in Switzerland")
    ch_median: float | None = Field(default=None, description="ElCom median for Switzerland, same component")
    not_found: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    source: str
    data_as_of: str | None = None


class Distribution(BaseModel):
    count: int = Field(description="Municipality-operator rows in the selection")
    municipalities: int
    min: float
    p10: float
    median: float
    p90: float
    max: float


class RankRow(BaseModel):
    rank: int
    municipality: Municipality
    operator: Operator
    value: float
    total: float


class Ranking(BaseModel):
    year: int
    category: str
    product: str
    component: str
    scope: str
    order: Literal["asc", "desc"]
    unit: str = UNIT
    rows: list[RankRow]
    truncated: bool = Field(description="True if the selection has more rows than returned")
    total_rows: int
    distribution: Distribution
    notes: list[str] = Field(default_factory=list)
    source: str
    data_as_of: str | None = None


class Place(BaseModel):
    kind: Literal["municipality", "operator"]
    name: str
    bfs: int | None = None
    canton: str | None = None
    postal_codes: list[str] = Field(default_factory=list)
    operators: list[Operator] = Field(
        default_factory=list, description="Grid operators of the municipality in the latest tariff year"
    )
    operator_id: int | None = None
    uid: str | None = None
    municipalities: list[Municipality] = Field(
        default_factory=list, description="Municipalities supplied by the operator in the latest year"
    )
    municipality_count: int | None = None
    match: str = Field(description="Why this matched: bfs, postal_code, uid, name")


class SearchResult(BaseModel):
    query: str
    latest_year: int
    results: list[Place]
    truncated: bool
    total_matches: int
    notes: list[str] = Field(default_factory=list)
    source: str = "BFS register, postal codes and ElCom operators via LINDAS (https://lindas.admin.ch)"
