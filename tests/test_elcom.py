"""Pure logic: rounding, changes, the 2026 break, the sum rule and source data quirks."""

from __future__ import annotations

import pytest

from conftest import load_fixture
from swiss_opendata_mcp import elcom
from swiss_opendata_mcp import queries as q
from swiss_opendata_mcp.sparql import parse_bindings

OBS = "https://energy.ld.admin.ch/elcom/electricityprice/observation/x"
MUN = "https://ld.admin.ch/municipality/"
OP = "https://energy.ld.admin.ch/elcom/electricityprice/operator/"


def row(**kw: str) -> dict[str, str]:
    base = {
        "obs": OBS,
        "mun": MUN + "351",
        "op": OP + "519",
        "opname": "Energie Wasser Bern",
        "period": "2027",
        "total": "31.113",
        "gridusage": "13.450",
        "metering": "1.813",
        "energy": "10.750",
        "charge": "2.800",
        "aidfee": "2.300",
    }
    base.update(kw)
    return base


@pytest.mark.parametrize(
    ("value", "expected"), [(31.113, 31.11), (22.005, 22.01), (15.263, 15.26), (0.0, 0.0), (-9.105, -9.11)]
)
def test_round_like_elcom(value: float, expected: float) -> None:
    assert elcom.r2(value) == expected


def test_change_uses_unrounded_values() -> None:
    c = elcom.change("total", 2020, 22.010, 2027, 31.113)
    assert (c.abs_rp, c.pct) == (9.10, 41.4)


def test_grid_incl_metering_and_sum() -> None:
    (o,), notes = elcom.resolve_observations([row()])
    assert notes == []
    assert elcom.r2(o.grid_incl_metering) == 15.26
    assert abs(o.sum_deviation) < 0.001
    comp = elcom.to_components(o)
    assert (comp.total, comp.grid, comp.metering, comp.grid_incl_metering) == (31.11, 13.45, 1.81, 15.26)


def test_before_2026_metering_is_none_and_grid_equals_grid_incl() -> None:
    (o,), _ = elcom.resolve_observations(
        [row(period="2020", total="22.010", gridusage="8.060", metering="", energy="9.000", charge="2.650")]
    )
    comp = elcom.to_components(o)
    assert comp.metering is None
    assert comp.grid == comp.grid_incl_metering == 8.06


def test_break_note_only_when_crossing_2026() -> None:
    a = elcom.resolve_observations(
        [row(period="2020", total="22.010", gridusage="8.060", metering="", energy="9.000", charge="2.650")]
    )[0]
    b = elcom.resolve_observations([row(obs=OBS + "2")])[0]
    note = elcom.metering_break_note(a + b)
    assert note is not None and "+89.4 %" in note and "+66.9 %" in note
    assert elcom.metering_break_note(a) is None
    assert not elcom.crosses_metering_break(2026, 2027)
    assert elcom.crosses_metering_break(2025, 2026)


def test_broken_sum_is_reported_not_raised() -> None:
    obs, notes = elcom.resolve_observations([row(total="35.000")])
    assert len(obs) == 1
    assert any("do not add up" in n and "35.000" in n for n in notes)


def test_two_values_in_one_observation_horgen_2020() -> None:
    """Werke Horgen 2020: total and charge carry two values each; the join yields four rows."""
    rows = [
        row(
            mun=MUN + "295",
            op=OP + "589",
            opname="Werke Horgen",
            period="2020",
            total=t,
            gridusage="6.961",
            metering="",
            energy="5.466",
            charge=c,
        )
        for t in ("16.077", "14.727")
        for c in ("0.000", "1.350")
    ]
    (o,), notes = elcom.resolve_observations(rows)
    assert (o.total, o.charge) == (16.077, 1.350)
    assert abs(o.sum_deviation) < 0.001
    assert len(notes) == 1 and "two values" in notes[0] and "14.727 / 16.077" in notes[0]


def test_sum_rule_holds_for_all_rows_2027() -> None:
    """PLAN.md: the rule holds for every H4 standard row of 2027 (2'242 rows)."""
    data = load_fixture(q.tariffs_year_query(2027, "H4", "standard"))
    observations, notes = elcom.resolve_observations(parse_bindings(data), year=2027)
    assert len(observations) == 2242
    assert notes == []
    assert max(abs(o.sum_deviation) for o in observations) <= 0.001 + 1e-9


def test_percentile_and_distribution() -> None:
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert elcom.percentile(values, 50) == 3.0
    assert elcom.percentile(values, 10) == pytest.approx(1.4)
    d = elcom.distribution(values, municipalities=5)
    assert (d.min, d.median, d.max, d.count) == (1.0, 3.0, 5.0, 5)


def test_competition_rank_ties() -> None:
    values = [10.0, 20.0, 20.0, 30.0]
    assert [elcom.competition_rank(v, values) for v in values] == [1, 2, 2, 4]


def test_compact_years() -> None:
    assert elcom.compact_years([2011, 2012, 2013, 2015, 2017, 2018]) == "2011-2013, 2015, 2017-2018"


def test_median_rows_do_not_get_derived_grid_incl_metering() -> None:
    m = elcom.to_median_year({"period": "2027", "total": "26.56", "gridusage": "10.95", "metering": "1.74"})
    assert m is not None
    assert not hasattr(m, "grid_incl_metering")
