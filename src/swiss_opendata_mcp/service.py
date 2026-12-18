"""Tool logic: validate input, query LINDAS, turn rows into answer models.

The MCP layer (server.py) only registers these coroutines; everything here is testable without MCP.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Sequence

from . import elcom
from . import queries as q
from .errors import InputError, LimitError, NotFoundError
from .lookup import Lookup, load_lookup, normalize
from .models import (
    COMPONENTS,
    Comparison,
    ComparisonRow,
    MedianSeries,
    Municipality,
    OperatorSeries,
    Ranking,
    RankRow,
    SearchResult,
    TariffHistory,
)
from .sparql import SparqlClient

ELCOM_SITE = "https://www.strompreis.elcom.admin.ch"
MAIN_CUBE = q.ELCOM
MAX_SEARCH = 20
MAX_COMPARE = 10
MAX_RANK = 25
DEFAULT_HISTORY_YEARS = 8


def validate_component(value: str) -> str:
    text = str(value).strip().lower()
    if text not in COMPONENTS:
        raise InputError(f"Invalid component {value!r}: use one of {', '.join(COMPONENTS)}.")
    return text


class Service:
    def __init__(self, client: SparqlClient | None = None) -> None:
        self.client = client or SparqlClient()
        self._lookup: Lookup | None = None
        self._data_as_of: str | None = None
        self._lock = asyncio.Lock()

    async def lookup(self) -> Lookup:
        async with self._lock:
            if self._lookup is None:
                self._lookup = await load_lookup(self.client)
            return self._lookup

    async def data_as_of(self) -> str | None:
        if self._data_as_of is None:
            rows = await self.client.select(q.static_query("cube_meta"))
            for r in rows:
                if r.get("cube") == MAIN_CUBE:
                    self._data_as_of = r.get("modified")
        return self._data_as_of

    # --- search_places -----------------------------------------------------------------------

    async def search_places(self, query: str, limit: int = 10) -> SearchResult:
        if not 1 <= limit <= MAX_SEARCH:
            raise LimitError(f"limit must be between 1 and {MAX_SEARCH}.")
        lk = await self.lookup()
        matches = lk.search(query)
        notes = []
        for p in matches[:limit]:
            if p.kind == "municipality" and not p.operators:
                notes.append(
                    f"{p.name} (BFS {p.bfs}) has no tariff data for {lk.latest_year}; it may have merged into "
                    "another municipality."
                )
        if not matches:
            notes.append("No match. Try another spelling, a postal code (e.g. 3013) or the BFS number.")
        return SearchResult(
            query=query,
            latest_year=lk.latest_year,
            results=matches[:limit],
            truncated=len(matches) > limit,
            total_matches=len(matches),
            notes=notes,
        )

    # --- get_tariff_history ------------------------------------------------------------------

    async def get_tariff_history(
        self,
        municipality: str | int,
        category: str = "H4",
        product: str = "standard",
        from_year: int | None = None,
        to_year: int | None = None,
        operator: str | None = None,
    ) -> TariffHistory:
        category, product = q.validate_category(category), q.validate_product(product)
        lk = await self.lookup()
        mun = lk.resolve_municipality(municipality)
        to_year = lk.latest_year if to_year is None else to_year
        from_year = to_year - DEFAULT_HISTORY_YEARS + 1 if from_year is None else from_year
        from_year, to_year = q.validate_year_range(from_year, to_year)
        rows, as_of = await asyncio.gather(
            self.client.select(q.tariff_history_query([mun.bfs], category, product, from_year, to_year)),
            self.data_as_of(),
        )
        observations, notes = elcom.resolve_observations(rows)
        if operator is not None:
            observations = self._filter_operator(observations, operator, mun)
        if not observations:
            raise NotFoundError(
                f"No {category}/{product} tariffs for {mun.name} (BFS {mun.bfs}) in {from_year}-{to_year}."
                + (" The cheapest product is published from 2018 on." if product == "cheapest" else "")
            )
        operators = {o.operator_id: lk.operator(o.operator_id, o.operator_name) for o in observations}
        notes += elcom.coverage_notes(mun.name, from_year, to_year, observations, operators)
        series = []
        for op_id, obs in elcom.by_operator(observations).items():
            per_year, dup_years = elcom.one_per_year(obs)
            if dup_years:
                notes.append(
                    f"{operators[op_id].name} has several {category} tariffs in {elcom.compact_years(dup_years)}; "
                    "the first is shown."
                )
            series.append(
                OperatorSeries(
                    operator=operators[op_id],
                    years=[elcom.to_tariff_year(o) for o in per_year],
                    changes=elcom.series_changes(per_year),
                )
            )
            note = elcom.metering_break_note(per_year)
            if note:
                notes.append(note)
        series.sort(key=lambda s: s.operator.name)
        if len(series) > 1:
            notes.insert(0, f"{mun.name} has {len(series)} grid operators; each has its own series.")
        return TariffHistory(
            municipality=mun,
            category=category,
            product=product,
            from_year=from_year,
            to_year=to_year,
            series=series,
            notes=notes,
            source=f"{ELCOM_SITE}/municipality/{mun.bfs}",
            data_as_of=as_of,
        )

    @staticmethod
    def _filter_operator(
        observations: list[elcom.Observation], operator: str, mun: Municipality
    ) -> list[elcom.Observation]:
        text = operator.strip()
        if text.isdigit():
            chosen = [o for o in observations if o.operator_id == int(text)]
        else:
            needle = normalize(text)
            chosen = [o for o in observations if needle and needle in normalize(o.operator_name)]
        if not chosen:
            names = sorted({f"{o.operator_name} (id {o.operator_id})" for o in observations})
            raise NotFoundError(
                f"Operator {operator!r} does not supply {mun.name} in this period. Available: {'; '.join(names)}."
            )
        return chosen

    # --- get_median_tariffs ------------------------------------------------------------------

    async def get_median_tariffs(
        self,
        scope: str = "CH",
        category: str = "H4",
        product: str = "standard",
        from_year: int | None = None,
        to_year: int | None = None,
    ) -> MedianSeries:
        category, product = q.validate_category(category), q.validate_product(product)
        scope = scope.strip().upper()
        lk = await self.lookup()
        to_year = lk.latest_year if to_year is None else to_year
        from_year = q.FIRST_YEAR if from_year is None else from_year
        from_year, to_year = q.validate_year_range(from_year, to_year)
        if scope in ("CH", "SWITZERLAND", "SCHWEIZ"):
            scope = "CH"
            query = q.median_swiss_query(category, product, from_year, to_year)
            source = ELCOM_SITE
        else:
            scope = q.validate_canton(scope)
            query = q.median_canton_query([scope], category, product, from_year, to_year)
            source = ELCOM_SITE
        rows, as_of = await asyncio.gather(self.client.select(query), self.data_as_of())
        years = [y for y in (elcom.to_median_year(r) for r in rows) if y is not None]
        if not years:
            raise NotFoundError(f"No median for {scope}, {category}/{product}, {from_year}-{to_year}.")
        years.sort(key=lambda y: y.year)
        peak = max(years, key=lambda y: y.total)
        notes = [elcom.MEDIAN_NOTE]
        if elcom.crosses_metering_break(years[0].year, years[-1].year):
            notes.append(
                "From 2026 the metering tariff has its own median; before, metering is part of the grid median. "
                "Compare totals across 2026, not grid medians."
            )
        return MedianSeries(
            scope=scope,
            category=category,
            product=product,
            years=years,
            changes=elcom.median_changes(rows),
            peak=peak,
            notes=notes,
            source=source,
            data_as_of=as_of,
        )

    # --- year table (compare, rank) ----------------------------------------------------------

    async def _year_table(self, year: int, category: str, product: str) -> list[elcom.Observation]:
        rows = await self.client.select(q.tariffs_year_query(year, category, product))
        observations, _ = elcom.resolve_observations(rows, year=year)
        if not observations:
            raise NotFoundError(f"No {category}/{product} tariffs published for {year}.")
        return observations

    async def _medians_for_year(
        self, year: int, category: str, product: str, cantons: Sequence[str]
    ) -> tuple[dict[str, str] | None, dict[str, dict[str, str]]]:
        swiss_q = q.median_swiss_query(category, product, year, year)
        tasks = [self.client.select(swiss_q)]
        if cantons:
            tasks.append(self.client.select(q.median_canton_query(sorted(set(cantons)), category, product, year, year)))
        results = await asyncio.gather(*tasks)
        swiss = results[0][0] if results[0] else None
        by_canton: dict[str, dict[str, str]] = {}
        if cantons:
            for r in results[1]:
                by_canton[q.CANTON_BY_NUMBER[elcom.tail_id(r["canton"])]] = r
        return swiss, by_canton

    @staticmethod
    def _median_value(row: dict[str, str] | None, component: str) -> float | None:
        if row is None or component == "grid_incl_metering":
            return None
        v = elcom.num(row.get(elcom.COMPONENT_MEASURE[component]))
        return None if v is None else elcom.r2(v)

    @staticmethod
    def _check_component_year(component: str, year: int) -> None:
        if component == "metering" and year < elcom.METERING_SEPARATE_FROM:
            raise InputError(
                f"The metering tariff is reported separately only from {elcom.METERING_SEPARATE_FROM}; "
                f"for {year} it is part of 'grid'. Use component 'grid_incl_metering' or 'grid'."
            )

    # --- compare_tariffs ---------------------------------------------------------------------

    async def compare_tariffs(
        self,
        municipalities: Sequence[str | int],
        year: int | None = None,
        category: str = "H4",
        product: str = "standard",
        component: str = "total",
    ) -> Comparison:
        category, product = q.validate_category(category), q.validate_product(product)
        component = validate_component(component)
        if len(municipalities) > MAX_COMPARE:
            raise LimitError(
                f"compare_tariffs takes at most {MAX_COMPARE} municipalities (got {len(municipalities)}). "
                "For more, use rank_municipalities with a canton."
            )
        lk = await self.lookup()
        resolved: list[Municipality] = []
        for value in municipalities:
            m = lk.resolve_municipality(value)
            if m.bfs not in {x.bfs for x in resolved}:
                resolved.append(m)
        if len(resolved) < 2:
            raise InputError("compare_tariffs needs at least 2 different municipalities.")
        year = q.validate_year(lk.latest_year if year is None else year)
        self._check_component_year(component, year)
        table, as_of = await asyncio.gather(self._year_table(year, category, product), self.data_as_of())
        cantons = [m.canton for m in resolved if m.canton]
        swiss, canton_medians = await self._medians_for_year(year, category, product, cantons)

        def value_of(o: elcom.Observation) -> float | None:
            return o.value(component)

        all_values = [v for v in (value_of(o) for o in table) if v is not None]
        canton_of = {bfs: m.canton for bfs, m in lk.municipalities.items()}
        rows: list[ComparisonRow] = []
        not_found: list[str] = []
        for m in resolved:
            obs = [o for o in table if o.bfs == m.bfs]
            if not obs:
                not_found.append(f"{m.name} (BFS {m.bfs}): no {category}/{product} tariff in {year}")
                continue
            canton_values = [v for o in table if canton_of.get(o.bfs) == m.canton and (v := value_of(o)) is not None]
            for o in obs:
                v = value_of(o)
                if v is None:
                    continue
                rows.append(
                    ComparisonRow(
                        municipality=m,
                        operator=lk.operator(o.operator_id, o.operator_name),
                        value=elcom.r2(v),
                        total=elcom.r2(o.total),
                        rank_ch=elcom.competition_rank(v, all_values),
                        rank_canton=elcom.competition_rank(v, canton_values) if m.canton else None,
                        canton_rows=len(canton_values) if m.canton else None,
                        canton_median=self._median_value(canton_medians.get(m.canton or ""), component),
                    )
                )
        rows.sort(key=lambda r: (r.value, r.municipality.name))
        notes = [
            f"Ranks: 1 = cheapest of {len(all_values)} municipality-operator rows in Switzerland ({year}).",
        ]
        if component == "grid_incl_metering":
            notes.append(elcom.MEDIAN_NOTE)
        per_mun = Counter(r.municipality.name for r in rows)
        multi = sorted(name for name, n in per_mun.items() if n > 1)
        if multi:
            notes.append(f"Several grid operators: {', '.join(multi)}; each is listed.")
        return Comparison(
            year=year,
            category=category,
            product=product,
            component=component,
            rows=rows,
            ch_rows=len(all_values),
            ch_median=self._median_value(swiss, component),
            not_found=not_found,
            notes=notes,
            source=ELCOM_SITE,
            data_as_of=as_of,
        )

    # --- rank_municipalities -----------------------------------------------------------------

    async def rank_municipalities(
        self,
        year: int | None = None,
        category: str = "H4",
        product: str = "standard",
        canton: str | None = None,
        component: str = "total",
        order: str = "desc",
        limit: int = 10,
    ) -> Ranking:
        category, product = q.validate_category(category), q.validate_product(product)
        component = validate_component(component)
        order = order.strip().lower()
        if order not in ("asc", "desc"):
            raise InputError("order must be 'asc' (cheapest first) or 'desc' (most expensive first).")
        if not 1 <= limit <= MAX_RANK:
            raise LimitError(
                f"limit must be between 1 and {MAX_RANK} (got {limit}). Narrow the selection with 'canton' "
                "and use the distribution in the answer for the rest."
            )
        scope = q.validate_canton(canton) if canton else "CH"
        lk = await self.lookup()
        year = q.validate_year(lk.latest_year if year is None else year)
        self._check_component_year(component, year)
        table, as_of = await asyncio.gather(self._year_table(year, category, product), self.data_as_of())
        selected = [
            o
            for o in table
            if o.value(component) is not None
            and (scope == "CH" or (o.bfs in lk.municipalities and lk.municipalities[o.bfs].canton == scope))
        ]
        if not selected:
            raise NotFoundError(f"No tariffs for {scope}, {category}/{product}, {year}.")

        def key(o: elcom.Observation) -> tuple[float, str]:
            v = o.value(component) or 0.0
            name = lk.municipalities[o.bfs].name if o.bfs in lk.municipalities else str(o.bfs)
            return (-v if order == "desc" else v, name)

        selected.sort(key=key)
        values = [o.value(component) or 0.0 for o in selected]
        rows = []
        for o in selected[:limit]:
            v = o.value(component) or 0.0
            rank = (
                elcom.competition_rank(v, values)
                if order == "asc"
                else 1 + sum(1 for x in values if elcom.r2(x) > elcom.r2(v))
            )
            mun = lk.municipalities.get(o.bfs) or Municipality(bfs=o.bfs, name=f"BFS {o.bfs}")
            rows.append(
                RankRow(
                    rank=rank,
                    municipality=mun,
                    operator=lk.operator(o.operator_id, o.operator_name),
                    value=elcom.r2(v),
                    total=elcom.r2(o.total),
                )
            )
        notes = [
            "Rows are municipality-operator combinations; a municipality with several grid operators appears "
            "once per operator. The distribution is computed over these rows and is not the official ElCom "
            "median (see get_median_tariffs)."
        ]
        return Ranking(
            year=year,
            category=category,
            product=product,
            component=component,
            scope=scope,
            order="asc" if order == "asc" else "desc",
            rows=rows,
            truncated=len(selected) > limit,
            total_rows=len(selected),
            distribution=elcom.distribution(values, len({o.bfs for o in selected})),
            notes=notes,
            source=ELCOM_SITE,
            data_as_of=as_of,
        )
