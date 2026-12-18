"""Short Markdown renderings of the answer models (text content for clients without structured output)."""

from __future__ import annotations

from collections.abc import Sequence

from .models import Change, Comparison, MedianSeries, Ranking, SearchResult, TariffHistory


def _f(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _place(name: str, canton: str | None, extra: str = "") -> str:
    """'Bern (BE)'; avoids 'Bibern (SH) (SH)' when the name already carries the canton."""
    parts = [] if canton is None or name.endswith(f"({canton})") else [canton]
    if extra:
        parts.append(extra)
    return f"{name} ({', '.join(parts)})" if parts else name


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def _changes(changes: Sequence[Change]) -> str:
    parts = []
    for c in changes:
        pct = "" if c.pct is None else f", {c.pct:+.1f} %"
        parts.append(f"{c.component} {c.from_value:.2f} -> {c.to_value:.2f} ({c.abs_rp:+.2f} Rp.{pct})")
    return "; ".join(parts)


def _footer(notes: Sequence[str], source: str, data_as_of: str | None) -> str:
    lines = [f"- {n}" for n in notes]
    lines.append(f"Source: ElCom via LINDAS, {source}" + (f" (data as of {data_as_of})" if data_as_of else ""))
    return "\n".join(lines)


def history(h: TariffHistory) -> str:
    m = h.municipality
    out = [
        f"**{_place(m.name, m.canton, f'BFS {m.bfs}')}**, {h.category}, {h.product}, {h.from_year}-{h.to_year}, "
        f"{h.unit}"
    ]
    for s in h.series:
        out.append(f"\n{s.operator.name} (operator {s.operator.id})")
        rows = [
            [
                str(y.year),
                _f(y.total),
                _f(y.grid),
                _f(y.metering),
                _f(y.grid_incl_metering),
                _f(y.energy),
                _f(y.charges),
                _f(y.grid_surcharge),
            ]
            for y in s.years
        ]
        out.append(
            _table(
                ["Year", "Total", "Grid", "Metering", "Grid+metering", "Energy", "Charges", "Grid surcharge"],
                rows,
            )
        )
        if s.changes:
            out.append("Change: " + _changes(s.changes))
    out.append(_footer(h.notes, h.source, h.data_as_of))
    return "\n".join(out)


def medians(s: MedianSeries) -> str:
    rows = [
        [
            str(y.year),
            _f(y.total),
            _f(y.grid),
            _f(y.metering),
            _f(y.energy),
            _f(y.charges),
            _f(y.grid_surcharge),
        ]
        for y in s.years
    ]
    out = [
        f"**Median {s.scope}**, {s.category}, {s.product}, {s.unit}",
        _table(["Year", "Total", "Grid", "Metering", "Energy", "Charges", "Grid surcharge"], rows),
    ]
    if s.changes:
        out.append("Change: " + _changes(s.changes))
    if s.peak:
        out.append(f"Highest total median: {s.peak.year} with {s.peak.total:.2f}")
    out.append(_footer(s.notes, s.source, s.data_as_of))
    return "\n".join(out)


def comparison(c: Comparison) -> str:
    rows = [
        [
            _place(r.municipality.name, r.municipality.canton),
            r.operator.name,
            _f(r.value),
            f"{r.rank_ch}/{c.ch_rows}",
            "-" if r.rank_canton is None else f"{r.rank_canton}/{r.canton_rows}",
            _f(r.canton_median),
        ]
        for r in c.rows
    ]
    out = [
        f"**{c.component}**, {c.category}, {c.product}, {c.year}, {c.unit}; CH median {_f(c.ch_median)}",
        _table(["Municipality", "Operator", c.component, "Rank CH", "Rank canton", "Canton median"], rows),
    ]
    if c.not_found:
        out.append("Not found: " + "; ".join(c.not_found))
    out.append(_footer(c.notes, c.source, c.data_as_of))
    return "\n".join(out)


def ranking(r: Ranking) -> str:
    rows = [
        [
            str(x.rank),
            _place(x.municipality.name, x.municipality.canton, f"BFS {x.municipality.bfs}"),
            x.operator.name,
            _f(x.value),
        ]
        for x in r.rows
    ]
    d = r.distribution
    title = "most expensive" if r.order == "desc" else "cheapest"
    out = [
        f"**{title} {len(r.rows)} of {r.total_rows}**, {r.scope}, {r.component}, {r.category}, {r.product}, {r.year}, "
        f"{r.unit}",
        _table(["Rank", "Municipality", "Operator", r.component], rows),
        f"Distribution ({d.count} rows, {d.municipalities} municipalities): min {d.min:.2f}, P10 {d.p10:.2f}, "
        f"median {d.median:.2f}, P90 {d.p90:.2f}, max {d.max:.2f}",
    ]
    out.append(_footer(r.notes, r.source, r.data_as_of))
    return "\n".join(out)


def search(s: SearchResult) -> str:
    rows = []
    for p in s.results:
        if p.kind == "municipality":
            ops = ", ".join(o.name for o in p.operators) or f"no data {s.latest_year}"
            codes = ", ".join(p.postal_codes[:6])
            rows.append(["municipality", _place(p.name, p.canton), f"BFS {p.bfs}", codes, ops])
        else:
            served = ", ".join(m.name for m in p.municipalities[:5])
            more = f" (+{(p.municipality_count or 0) - 5})" if (p.municipality_count or 0) > 5 else ""
            rows.append(["operator", p.name, f"id {p.operator_id}", p.uid or "", served + more])
    out = [
        f"Search {s.query!r}: {len(s.results)} of {s.total_matches} matches",
        _table(["Kind", "Name", "Id", "Postal codes / UID", f"Operators / municipalities {s.latest_year}"], rows),
    ]
    out += [f"- {n}" for n in s.notes]
    out.append(f"Source: {s.source}")
    return "\n".join(out)
