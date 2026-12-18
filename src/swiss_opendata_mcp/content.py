"""Static context for MCP resources and the prompt."""

from __future__ import annotations

# Source: schema:description@de of the category concepts in the ElCom graph (query in docs/data-model.md),
# commas restored (the source uses apostrophes as separators).
CATEGORIES_MD = """\
# ElCom consumption categories

Tariffs are published per typical consumption profile. Prices in Rp./kWh excl. VAT.

| Category | kWh/year | Profile (ElCom, German original) |
|---|---|---|
| H1 | 1'600 | 2-Zimmerwohnung mit Elektroherd |
| H2 | 2'500 | 4-Zimmerwohnung mit Elektroherd |
| H3 | 4'500 | 4-Zimmerwohnung mit Elektroherd und Elektroboiler |
| H4 | 4'500 | 5-Zimmerwohnung mit Elektroherd und Tumbler (ohne Elektroboiler) - the usual reference household |
| H5 | 7'500 | 5-Zimmer-Einfamilienhaus mit Elektroherd, Elektroboiler und Tumbler |
| H6 | 25'000 | 5-Zimmer-Einfamilienhaus mit Elektroherd, Elektroboiler, Tumbler und elektrischer Widerstandsheizung |
| H7 | 13'000 | 5-Zimmer-Einfamilienhaus mit Elektroherd, Elektroboiler, Tumbler, Wärmepumpe 5 kW zur Beheizung |
| H8 | 7'500 | Grosse, hoch elektrifizierte Eigentumswohnung |
| C1 | 8'000 | Kleinstbetrieb, max. beanspruchte Leistung 8 kW |
| C2 | 30'000 | Kleinbetrieb, max. 15 kW |
| C3 | 150'000 | Mittlerer Betrieb, max. 50 kW |
| C4 | 500'000 | Grosser Betrieb, max. 150 kW, Niederspannung |
| C5 | 500'000 | Grosser Betrieb, max. 150 kW, Mittelspannung, eigene Transformatorenstation |
| C6 | 1'500'000 | Grosser Betrieb, max. 400 kW, Mittelspannung, eigene Transformatorenstation |
| C7 | 7'500'000 | Grosser Betrieb, max. 1'630 kW, Mittelspannung, eigene Transformatorenstation |

Products: `standard` (the default tariff, all years) and `cheapest` (cheapest product of the operator,
from 2018; in 2027 only about 70 operators publish one).
"""

COMPONENTS_MD = """\
# Tariff components (ElCom electricity price cube)

All values in Rp./kWh excluding VAT, per municipality, grid operator, year, category and product.
Fixed annual fees are spread over the profile's consumption, so the values are comparable per kWh.

| Field | ElCom name (German) | Meaning |
|---|---|---|
| total | Total | What the profile pays per kWh, excl. VAT |
| grid | Netznutzung | Use of the distribution grid. **Includes metering before 2026.** |
| metering | Messtarif | Metering; reported separately only **from 2026** |
| grid_incl_metering | Netznutzung + Messtarif | Grid figure that is comparable across 2026 (computed here) |
| energy | Energie | Electricity supplied |
| charges | Abgaben an das Gemeinwesen | Municipal and cantonal levies |
| grid_surcharge | Netzzuschlag gem. Art. 35 EnG | Federal surcharge (2.30 since 2018); in the cube labelled Förderabgaben (KEV) |

Rule: `total = grid + energy + charges + grid_surcharge (+ metering from 2026)`. The rule holds for every row of
2027; rows that break it in the source are reported as a note, not hidden.

## Pitfalls

1. **Break 2026.** From tariff year 2026 the metering tariff is its own component. Comparing `grid` of 2025
   with `grid` of 2026 understates the increase. Use `grid_incl_metering`. Example Bern (H4): grid 2020 -> 2027
   is +66.9 % naively, +89.4 % comparably.
2. **Medians do not add up.** ElCom computes a median per component. The sum of component medians is not the
   total median, and `grid_incl_metering` cannot be derived from medians.
3. **Several operators.** In 2027, 127 municipalities have more than one grid operator (up to 4). Each
   operator has its own tariff; there is no single municipal price.
4. **Mergers.** Data are published per municipality as it existed in the tariff year. A merged municipality's
   series starts with the merger; v1 does not chain the former municipalities.
5. **Tariffs, not bills.** VAT, power prices of business tariffs and individual contracts are not included.
"""


def analyze_prompt(municipality: str, since: str) -> str:
    return f"""\
Analyze how electricity tariffs in {municipality} developed since {since}, using the swiss-opendata tools.

1. Call search_places for "{municipality}" and take the BFS number. If several grid operators supply it,
   keep all of them.
2. Call get_tariff_history with that BFS number, category H4, from_year {since}.
3. Call get_median_tariffs with scope CH (and the canton) for the same years.
4. Answer with a short table: first and last year for total and grid incl. metering, the change in Rp./kWh
   and %, and the Swiss median total for comparison.
5. Mention that ElCom reports the metering tariff separately from 2026, and that grid incl. metering is the
   comparable figure.
6. Report numbers and the source link only. Do not judge or rank the grid operator.
"""
