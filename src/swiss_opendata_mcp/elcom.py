"""Pure functions: SPARQL rows -> tariff models. No network, no MCP.

Domain rules handled here:

* The components add up to the total: ``total = grid + energy + charges + grid_surcharge (+ metering)``.
  Rows that break the rule are kept and reported as a note.
* Break 2026: ElCom reports the metering tariff separately from 2026 on; before, it is part of grid
  usage. ``grid_incl_metering`` is the comparable grid figure across the break.
* An observation can carry two values for the same measure (source data error, e.g. Horgen 2020).
  The combination whose components add up to the total is used, and the ambiguity is reported.
* Medians are computed per component by ElCom and do not add up; nothing is derived from them.
"""

from __future__ import annotations

import itertools
import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .models import (
    Change,
    Components,
    Distribution,
    MedianYear,
    Operator,
    TariffYear,
)

METERING_SEPARATE_FROM = 2026
SUM_TOLERANCE = 0.01
MEASURES = ("total", "gridusage", "metering", "energy", "charge", "aidfee")

# component name in the answers -> measure in the cube
COMPONENT_MEASURE = {
    "total": "total",
    "grid": "gridusage",
    "metering": "metering",
    "energy": "energy",
    "charges": "charge",
    "grid_surcharge": "aidfee",
}


def num(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    try:
        result = float(value)
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def r2(value: float) -> float:
    """Round to 2 decimals like the ElCom website (half away from zero on the 3-decimal source)."""
    return math.floor(abs(value) * 100 + 0.5 + 1e-9) / 100 * (1 if value >= 0 else -1)


def r1(value: float) -> float:
    return math.floor(abs(value) * 10 + 0.5 + 1e-9) / 10 * (1 if value >= 0 else -1)


def tail_id(iri: str) -> int:
    return int(iri.rstrip("/").rsplit("/", 1)[-1])


@dataclass(frozen=True)
class Observation:
    """One resolved observation with raw (unrounded) values."""

    obs: str
    bfs: int
    year: int
    operator_id: int
    operator_name: str
    total: float
    gridusage: float
    metering: float | None
    energy: float
    charge: float
    aidfee: float
    grid_tariff_name: str | None = None
    energy_tariff_name: str | None = None

    @property
    def component_sum(self) -> float:
        return self.gridusage + self.energy + self.charge + self.aidfee + (self.metering or 0.0)

    @property
    def sum_deviation(self) -> float:
        return self.component_sum - self.total

    @property
    def grid_incl_metering(self) -> float:
        return self.gridusage + (self.metering or 0.0)

    def value(self, component: str) -> float | None:
        if component == "grid_incl_metering":
            return self.grid_incl_metering
        result: float | None = getattr(self, COMPONENT_MEASURE[component])
        return result


def _first(values: Iterable[str]) -> str | None:
    cleaned = sorted({v.strip() for v in values if v and v.strip()})
    return cleaned[0] if cleaned else None


def resolve_observations(
    rows: Sequence[dict[str, str]], year: int | None = None
) -> tuple[list[Observation], list[str]]:
    """Group SPARQL rows by observation and resolve multi-valued measures.

    ``year`` is used when the query fixed the period and did not select it.
    """
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        groups[row.get("obs") or repr(sorted(row.items()))].append(row)

    observations: list[Observation] = []
    notes: list[str] = []
    for obs, members in groups.items():
        first = members[0]
        period = int(first["period"]) if first.get("period") else year
        if period is None:
            raise ValueError("Row without period and no year given")
        candidates: dict[str, list[float | None]] = {}
        for m in MEASURES:
            values = sorted({v for v in (num(r.get(m)) for r in members) if v is not None})
            candidates[m] = list(values) if values else [None]
        combos = [dict(zip(MEASURES, c, strict=True)) for c in itertools.product(*candidates.values())]

        def deviation(c: dict[str, float | None]) -> float:
            parts = [c[m] or 0.0 for m in MEASURES if m != "total"]
            return abs(sum(parts) - (c["total"] or 0.0))

        # round the deviation: float noise must not decide between two exact combinations
        best = min(combos, key=lambda c: (round(deviation(c), 3), -(c["total"] or 0.0)))
        missing = [m for m in ("total", "gridusage", "energy", "charge", "aidfee") if best[m] is None]
        if missing:
            continue  # incomplete observation; the query requires these measures, so this is defensive
        record = Observation(
            obs=obs,
            bfs=tail_id(first["mun"]),
            year=period,
            operator_id=tail_id(first["op"]),
            operator_name=first.get("opname", "").strip(),
            total=best["total"] or 0.0,
            gridusage=best["gridusage"] or 0.0,
            metering=best["metering"],
            energy=best["energy"] or 0.0,
            charge=best["charge"] or 0.0,
            aidfee=best["aidfee"] or 0.0,
            grid_tariff_name=_first(r.get("gridname", "") for r in members),
            energy_tariff_name=_first(r.get("energyname", "") for r in members),
        )
        if len(combos) > 1:
            multi = ", ".join(
                f"{m} {' / '.join(f'{v:.3f}' for v in candidates[m] if v is not None)}"
                for m in MEASURES
                if len(candidates[m]) > 1
            )
            notes.append(
                f"Source data ambiguity: ElCom lists two values for one observation "
                f"(BFS {record.bfs}, {record.operator_name}, {record.year}: {multi}). "
                f"Shown: the combination whose components add up to the total ({record.total:.3f})."
            )
        observations.append(record)
    for o in observations:
        if abs(o.sum_deviation) > SUM_TOLERANCE:
            notes.append(
                f"Components do not add up to the total in the source data (BFS {o.bfs}, {o.operator_name}, "
                f"{o.year}): sum {o.component_sum:.3f} vs total {o.total:.3f}."
            )
    observations.sort(key=lambda o: (o.bfs, o.year, o.operator_name, o.operator_id, o.total))
    return observations, notes


def to_components(o: Observation) -> Components:
    return Components(
        total=r2(o.total),
        grid=r2(o.gridusage),
        metering=None if o.metering is None else r2(o.metering),
        grid_incl_metering=r2(o.grid_incl_metering),
        energy=r2(o.energy),
        charges=r2(o.charge),
        grid_surcharge=r2(o.aidfee),
    )


def to_tariff_year(o: Observation) -> TariffYear:
    return TariffYear(
        year=o.year,
        grid_tariff_name=o.grid_tariff_name,
        energy_tariff_name=o.energy_tariff_name,
        **to_components(o).model_dump(),
    )


def change(component: str, from_year: int, from_value: float, to_year: int, to_value: float) -> Change:
    pct = None if from_value == 0 else r1((to_value - from_value) / from_value * 100)
    return Change(
        component=component,
        from_year=from_year,
        to_year=to_year,
        from_value=r2(from_value),
        to_value=r2(to_value),
        abs_rp=r2(to_value - from_value),
        pct=pct,
    )


HISTORY_CHANGE_COMPONENTS = ("total", "grid_incl_metering", "energy", "charges", "grid_surcharge")


def series_changes(observations: Sequence[Observation]) -> list[Change]:
    """Changes first -> last year of one operator's series (one observation per year)."""
    if len(observations) < 2:
        return []
    a, b = observations[0], observations[-1]
    result = []
    for comp in HISTORY_CHANGE_COMPONENTS:
        va, vb = a.value(comp), b.value(comp)
        if va is not None and vb is not None:
            result.append(change(comp, a.year, va, b.year, vb))
    return result


def crosses_metering_break(from_year: int, to_year: int) -> bool:
    return from_year < METERING_SEPARATE_FROM <= to_year


def metering_break_note(observations: Sequence[Observation]) -> str | None:
    """Explain the 2026 break with the naive vs comparable grid change of the series."""
    if len(observations) < 2 or not crosses_metering_break(observations[0].year, observations[-1].year):
        return None
    a, b = observations[0], observations[-1]
    naive = change("grid", a.year, a.gridusage, b.year, b.gridusage)
    fair = change("grid_incl_metering", a.year, a.grid_incl_metering, b.year, b.grid_incl_metering)
    return (
        f"Break 2026 ({a.operator_name}): ElCom reports the metering tariff separately from 2026 on; before, "
        f"it was part of grid usage. Comparable grid change {a.year}->{b.year} (grid incl. metering): "
        f"{fair.from_value:.2f} -> {fair.to_value:.2f}, {fair.pct:+.1f} %. Grid alone would show "
        f"{naive.pct:+.1f} %, which is not comparable."
    )


def by_operator(observations: Sequence[Observation]) -> dict[int, list[Observation]]:
    groups: dict[int, list[Observation]] = defaultdict(list)
    for o in observations:
        groups[o.operator_id].append(o)
    return dict(groups)


def one_per_year(observations: Sequence[Observation]) -> tuple[list[Observation], list[int]]:
    """Keep one observation per year (several tariffs of one operator are rare). Returns duplicates' years."""
    seen: dict[int, Observation] = {}
    dup_years: list[int] = []
    for o in observations:
        if o.year in seen:
            dup_years.append(o.year)
            continue
        seen[o.year] = o
    return [seen[y] for y in sorted(seen)], sorted(set(dup_years))


def coverage_notes(
    municipality_name: str,
    from_year: int,
    to_year: int,
    observations: Sequence[Observation],
    operators: dict[int, Operator],
) -> list[str]:
    notes: list[str] = []
    years = sorted({o.year for o in observations})
    if years and years[0] > from_year:
        notes.append(
            f"Data for {municipality_name} start in {years[0]} (requested {from_year}). Municipal mergers are "
            "not chained in v1: earlier years may be listed under the former municipalities."
        )
    if years and years[-1] < to_year:
        notes.append(f"Data for {municipality_name} end in {years[-1]} (requested up to {to_year}).")
    all_years = set(years)
    for op_id, obs in by_operator(observations).items():
        op_years = {o.year for o in obs}
        if op_years != all_years:
            name = operators[op_id].name if op_id in operators else str(op_id)
            notes.append(f"{name} supplies {municipality_name} only in {compact_years(sorted(op_years))}.")
    return notes


def compact_years(years: Sequence[int]) -> str:
    if not years:
        return "-"
    parts: list[str] = []
    start = prev = years[0]
    for y in [*years[1:], None]:
        if y is not None and y == prev + 1:
            prev = y
            continue
        parts.append(str(start) if start == prev else f"{start}-{prev}")
        if y is not None:
            start = prev = y
    return ", ".join(parts)


# --- medians ---------------------------------------------------------------------------------


def to_median_year(row: dict[str, str]) -> MedianYear | None:
    total = num(row.get("total"))
    if total is None:
        return None

    def opt(key: str) -> float | None:
        v = num(row.get(key))
        return None if v is None else r2(v)

    return MedianYear(
        year=int(row["period"]),
        total=r2(total),
        grid=opt("gridusage"),
        metering=opt("metering"),
        energy=opt("energy"),
        charges=opt("charge"),
        grid_surcharge=opt("aidfee"),
    )


def median_changes(rows: Sequence[dict[str, str]]) -> list[Change]:
    ordered = sorted((r for r in rows if num(r.get("total")) is not None), key=lambda r: int(r["period"]))
    if len(ordered) < 2:
        return []
    a, b = ordered[0], ordered[-1]
    result = []
    for comp, measure in (("total", "total"), ("energy", "energy"), ("grid_surcharge", "aidfee")):
        va, vb = num(a.get(measure)), num(b.get(measure))
        if va is not None and vb is not None:
            result.append(change(comp, int(a["period"]), va, int(b["period"]), vb))
    return result


MEDIAN_NOTE = (
    "ElCom computes the median separately for each component, so component medians do not add up to the "
    "total median, and grid + metering cannot be derived from medians."
)


# --- distribution and ranking ----------------------------------------------------------------


def percentile(values: Sequence[float], p: float) -> float:
    """Linear interpolation between closest ranks (same as numpy's default)."""
    if not values:
        raise ValueError("percentile of empty sequence")
    ordered = sorted(values)
    k = (len(ordered) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def distribution(values: Sequence[float], municipalities: int) -> Distribution:
    return Distribution(
        count=len(values),
        municipalities=municipalities,
        min=r2(min(values)),
        p10=r2(percentile(values, 10)),
        median=r2(percentile(values, 50)),
        p90=r2(percentile(values, 90)),
        max=r2(max(values)),
    )


def competition_rank(value: float, values: Sequence[float]) -> int:
    """1 = lowest value; ties share the rank (rounded to the displayed precision)."""
    v = r2(value)
    return 1 + sum(1 for x in values if r2(x) < v)
