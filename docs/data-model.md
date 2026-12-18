# Data model: the ElCom electricity price cube on LINDAS

This page explains the data behind `swiss-opendata-mcp` for readers who do not write SPARQL.
State of the source: 18.12.2026.

## Where the data live

[LINDAS](https://lindas.admin.ch) is the Linked Data service of the Swiss federal administration. The Federal
Electricity Commission (ElCom) publishes its tariff data there as RDF *cubes*: tables in which every row
(an *observation*) has key dimensions and measures.

- SPARQL endpoint: `POST https://ld.admin.ch/query` (form field `query`, `Accept: application/sparql-results+json`)
- Graph: `https://lindas.admin.ch/elcom/electricityprice`
- The same numbers appear on the ElCom website, e.g. <https://www.strompreis.elcom.admin.ch/municipality/351>

| Cube | Content | Keys |
|---|---|---|
| `https://energy.ld.admin.ch/elcom/electricityprice` | Tariff per grid operator and municipality | municipality, operator, period, category, product |
| `…/electricityprice-canton` | Median per canton | canton, period, category, product |
| `…/electricityprice-swiss` | Median for Switzerland | period, category, product |
| `…/sunshine`, `-cat`, `-median`, `-cat-median` | Sunshine indicators (grid costs, outages); not used in v1 | operator, period |

All cubes share one graph. Median observations are therefore reached through the cube's observation set
(`<cube> cube:observationSet ?set . ?set cube:observation ?obs`), not by their dimensions alone.

Names come from two neighbouring graphs: the BFS register `https://lindas.admin.ch/fso/register` (municipality
name, BFS number, canton) and `https://lindas.admin.ch/territorial` (postal codes).

## Dimensions and measures

Prefix `d:` = `https://energy.ld.admin.ch/elcom/electricityprice/dimension/`.

| Dimension | Kind | Values / remark | In the tools |
|---|---|---|---|
| `d:municipality` | key | `https://ld.admin.ch/municipality/<BFS number>`, e.g. 351 = Bern | `municipality.bfs` |
| `d:operator` | key | `…/electricityprice/operator/<ElCom id>` with `schema:name`, `schema:identifier` (UID), `schema:url`; 759 operators | `operator` |
| `d:period` | key | `xsd:gYear`, 2011–2027 | `year` |
| `d:category` | key | `…/category/H1`–`H8`, `C1`–`C7` (resource `elcom://categories`) | `category` |
| `d:product` | key | `standard` (all years), `cheapest` (from 2018) | `product` |
| `d:total` | measure | Total, Rp./kWh excl. VAT | `total` |
| `d:gridusage` | measure | Grid usage incl. fixed fees spread over the profile | `grid` |
| `d:meteringrate` | measure | Metering, **only from 2026**; empty before | `metering` |
| `d:energy` | measure | Energy | `energy` |
| `d:charge` | measure | Charges to the community (Abgaben) | `charges` |
| `d:aidfee` | measure | Grid surcharge under Art. 35 EnG (cube label: Förderabgaben KEV); 2.30 since 2018 | `grid_surcharge` |
| `d:gridusagename`, `d:energyname` | text | Tariff names of the operator | `grid_tariff_name`, `energy_tariff_name` |
| `d:fixcosts` | measure | Fixed costs CHF/year; the cube states the unit as kWh/year (metadata error); not used | – |

## Rules the server relies on, and where the source breaks them

**Sum rule.** `total = grid + energy + charges + grid_surcharge (+ metering from 2026)`. For H4 standard it holds in
all 2'242 rows of 2027 (deviation ≤ 0.001) and in all 2020 rows except one observation (below). The server checks
every row and reports deviations as a note.

**Break 2026.** Before 2026 the metering tariff is part of grid usage; from 2026 it is a separate measure. A naive
comparison of `grid` across 2026 understates the increase. The tools add `grid_incl_metering`
(= `grid` before 2026, `grid + metering` from 2026). Bern, H4: grid 8.06 → 13.45 (+66.9 %) naively,
grid incl. metering 8.06 → 15.26 (+89.4 %) comparably.

**Two values in one observation.** Werke Horgen (BFS 295), 2020, carries two values for `total` (14.727 and 16.077)
and for `charge` (0.000 and 1.350) in the same observation. A plain join returns four rows. The server groups by
observation, takes the combination whose components add up to the total, and reports the ambiguity.

**Medians are per component.** ElCom computes the median of each component separately, so component medians do not
add up to the total median, and grid + metering cannot be derived from medians.

**Several operators per municipality.** In 2027, 127 municipalities have more than one grid operator (up to four,
e.g. BFS 4324). Every tool lists all of them.

**Mergers.** Data are published per municipality as it existed in the tariff year. A merged municipality's series
starts with the merger; v1 does not chain the former municipalities.

## Coverage (H4, standard)

| Year | Observations | Operators | Municipalities |
|---|---|---|---|
| 2011 | 2'862 | 712 | 2'604 |
| 2027 | 2'245 | 536 | 2'109 |

## Example query

Time series of Bern (template `src/swiss_opendata_mcp/queries/tariff_history.rq`). Parameters are only ever
inserted as validated IRIs or typed literals in `VALUES` blocks, never as free text.

```sparql
PREFIX d: <https://energy.ld.admin.ch/elcom/electricityprice/dimension/>
PREFIX schema: <http://schema.org/>
SELECT ?obs ?period ?opname ?total ?gridusage ?metering ?energy ?charge ?aidfee WHERE {
  VALUES ?mun { <https://ld.admin.ch/municipality/351> }
  VALUES ?cat { <https://energy.ld.admin.ch/elcom/electricityprice/category/H4> }
  VALUES ?prod { <https://energy.ld.admin.ch/elcom/electricityprice/product/standard> }
  VALUES ?period { "2020"^^<http://www.w3.org/2001/XMLSchema#gYear> "2027"^^<http://www.w3.org/2001/XMLSchema#gYear> }
  GRAPH <https://lindas.admin.ch/elcom/electricityprice> {
    ?obs d:municipality ?mun ; d:category ?cat ; d:product ?prod ; d:period ?period ; d:operator ?op ;
         d:total ?total ; d:gridusage ?gridusage ; d:energy ?energy ; d:charge ?charge ; d:aidfee ?aidfee .
    OPTIONAL { ?obs d:meteringrate ?metering }
    ?op schema:name ?opname .
  }
} ORDER BY ?period
```

| period | opname | total | gridusage | metering | energy | charge | aidfee |
|---|---|---|---|---|---|---|---|
| 2020 | Energie Wasser Bern | 22.010 | 8.060 | | 9.000 | 2.650 | 2.300 |
| 2027 | Energie Wasser Bern | 31.113 | 13.450 | 1.813 | 10.750 | 2.800 | 2.300 |

Typical response times: 0.7–2 s per query; the server caches responses on disk for 24 hours.
