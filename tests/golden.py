"""Gold questions G1-G8 (PLAN.md, section 3). Expected values as of 18.12.2026, source LINDAS; G1 also checked
against strompreis.elcom.admin.ch. Used offline (fixtures) and live (marker ``live``)."""

from __future__ import annotations

from swiss_opendata_mcp.models import TariffHistory, TariffYear
from swiss_opendata_mcp.service import Service

EXPECTED_AS_OF = "2026-12-18"


def _bern_2027(h: TariffHistory) -> TariffYear:
    (series,) = h.series
    return next(y for y in series.years if y.year == 2027)


async def g1_total_bern_2027(svc: Service) -> None:
    h = await svc.get_tariff_history(351, from_year=2027, to_year=2027)
    y = _bern_2027(h)
    assert (y.total, y.grid, y.metering, y.energy, y.charges, y.grid_surcharge) == (
        31.11,
        13.45,
        1.81,
        10.75,
        2.80,
        2.30,
    )
    assert h.source == "https://www.strompreis.elcom.admin.ch/municipality/351"


async def g2_total_change_bern(svc: Service) -> None:
    h = await svc.get_tariff_history(351, from_year=2020, to_year=2027)
    change = next(c for c in h.series[0].changes if c.component == "total")
    assert (change.from_value, change.to_value, change.abs_rp, change.pct) == (22.01, 31.11, 9.10, 41.4)


async def g3_grid_break_bern(svc: Service) -> None:
    h = await svc.get_tariff_history(351, from_year=2020, to_year=2027)
    change = next(c for c in h.series[0].changes if c.component == "grid_incl_metering")
    assert (change.from_value, change.to_value, change.pct) == (8.06, 15.26, 89.4)
    assert any("+89.4 %" in n and "+66.9 %" in n for n in h.notes)


async def g4_swiss_median(svc: Service) -> None:
    m = await svc.get_median_tariffs("CH", from_year=2011, to_year=2027)
    y2027 = next(y for y in m.years if y.year == 2027)
    assert y2027.total == 26.56
    assert m.peak is not None and (m.peak.year, m.peak.total) == (2024, 32.14)


async def g5_postal_code(svc: Service) -> None:
    r = await svc.search_places("3013")
    assert [(p.name, p.bfs) for p in r.results] == [("Bern", 351)]


async def g6_most_expensive(svc: Service) -> None:
    r = await svc.rank_municipalities(year=2027, limit=1)
    top = r.rows[0]
    assert (top.municipality.name, top.municipality.bfs, top.operator.name, top.value) == (
        "Kestenholz",
        2403,
        "Energie Kestenholz",
        45.88,
    )


async def g7_several_operators(svc: Service) -> None:
    h = await svc.get_tariff_history(4324, from_year=2027, to_year=2027)
    names = sorted(s.operator.name for s in h.series)
    assert len(names) == 4, names
    assert all(len(s.years) == 1 for s in h.series)


async def g8_operator_of_bern(svc: Service) -> None:
    r = await svc.search_places("3013")
    (op,) = r.results[0].operators
    assert (op.name, op.uid) == ("Energie Wasser Bern", "CHE-109.954.395")


GOLDEN = [
    g1_total_bern_2027,
    g2_total_change_bern,
    g3_grid_break_bern,
    g4_swiss_median,
    g5_postal_code,
    g6_most_expensive,
    g7_several_operators,
    g8_operator_of_bern,
]
