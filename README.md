# swiss-opendata-mcp

**Ask an AI assistant about Swiss electricity tariffs, answered from official ElCom open data.**

[![CI](https://github.com/Rymensymen/swiss-opendata-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Rymensymen/swiss-opendata-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11–3.13](https://img.shields.io/badge/python-3.11%E2%80%933.13-blue.svg)

An [MCP](https://modelcontextprotocol.io) server over the tariff cubes of the Swiss Federal Electricity Commission
(ElCom) on [LINDAS](https://lindas.admin.ch), the federal Linked Data service. It covers every municipality and
grid operator from 2011 to the latest published year, with numbers identical to
[strompreis.elcom.admin.ch](https://www.strompreis.elcom.admin.ch).

## Demo

> **«Wie haben sich die Netztarife in Bern seit 2020 entwickelt?»**
> *How have grid tariffs in Bern developed since 2020?*

The assistant calls `search_places` → `get_tariff_history` → `get_median_tariffs` and answers
(H4 household, standard product, Rp./kWh excl. VAT, data as of 18.12.2026):

| | 2020 | 2027 | Change |
|---|---|---|---|
| Bern, grid incl. metering | 8.06 | 15.26 | +89 % |
| Bern, total | 22.01 | 31.11 | +41 % |
| Swiss median, total | 20.71 | 26.56 | +28 % |

From 2026 ElCom reports the metering tariff separately; before, it was part of the grid tariff. Comparing the
grid tariff alone would show +67 % instead of +89 %. The server handles this break, so the assistant does not
have to know it.

## Start in 3 steps

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv tool install git+https://github.com/Rymensymen/swiss-opendata-mcp
claude mcp add swiss-opendata -- swiss-opendata-mcp          # Claude Code
```

For Claude Desktop or any other MCP client, add to the client's configuration (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "swiss-opendata": { "command": "swiss-opendata-mcp" }
  }
}
```

Then ask, for example: *«Wo ist Strom 2027 im Kanton Zürich am günstigsten?»* (Where is electricity cheapest in
the canton of Zurich in 2027?), *«Vergleiche Zürich, Basel, Genf und Lugano für ein Einfamilienhaus mit
Wärmepumpe (H7)»* (Compare Zurich, Basel, Geneva and Lugano for a house with a heat pump), *«Welcher Anteil des
Strompreises in Bern ist Netz?»* (Which share of Bern's electricity price is grid?).

Behind a TLS-inspecting proxy, point the standard variable `SSL_CERT_FILE` to your CA bundle.

## Tools

| Tool | What for | Example question |
|---|---|---|
| `search_places` | Find a municipality (name, postal code, BFS number) or grid operator (name, UID) | «Welche Gemeinde ist 3013?» |
| `get_tariff_history` | Time series of one municipality per operator, all components, change first → last year | «Wie hat sich der Strompreis in Bern seit 2020 entwickelt?» |
| `get_median_tariffs` | Official ElCom median for Switzerland or a canton | «Wie hoch ist der Schweizer Median 2027?» |
| `compare_tariffs` | 2–10 municipalities in one year, with rank in Switzerland and canton | «Ist Bern teurer als Thun und Biel?» |
| `rank_municipalities` | Most expensive or cheapest municipalities plus the distribution | «Wo ist Strom 2027 am teuersten?» |

Resources `elcom://categories` (consumption profiles H1–H8, C1–C7) and `elcom://components` (what each component
means, and the pitfalls) give the assistant context without a tool call. The prompt `analyze_tariff_trend`
sets out the steps for a trend analysis.

Every answer carries structured output (Pydantic models) plus a short Markdown table, the source link and the
date of the data. Answers stay below about 4'000 tokens; a request that would exceed this gets a clear message
with a suggestion, never a silent cut.

## How it is built

```mermaid
flowchart LR
    A[AI assistant] -- MCP stdio --> S[swiss-opendata-mcp]
    S --> C[(disk cache 24 h)]
    C -- SPARQL over HTTPS --> L[LINDAS ld.admin.ch]
    L --> E[ElCom electricity price cubes]
```

- `server.py` only registers tools, resources and the prompt (official `mcp` SDK 2.x, `MCPServer`).
- `service.py` and `elcom.py` hold the logic as plain functions: the sum rule, the 2026 break, source data
  quirks, rankings and distributions. `queries/*.rq` are the SPARQL templates.
- Parameters reach SPARQL only as validated IRIs or typed literals in `VALUES` blocks; search runs locally on
  lists loaded once, so free text never enters a query.

The cube structure is explained for non-SPARQL readers in [docs/data-model.md](docs/data-model.md).

## How it is tested

- **Offline** (every push, Python 3.11–3.13): parsers, the sum rule over all 2'242 rows of 2027, the 2026 break,
  input validation including injection attempts, size limits, and the MCP protocol through an in-memory client.
  LINDAS responses are recorded fixtures (`scripts/record_fixtures.py`).
- **Live** (weekly and on demand): eight gold questions against LINDAS. A deviation opens an issue instead of
  turning `main` red, because ElCom occasionally corrects data.

| # | Question | Expected | Last live run |
|---|---|---|---|
| G1 | Total Bern, H4, 2027 | 31.11 (grid 13.45, metering 1.81, energy 10.75, charges 2.80, surcharge 2.30); same as the ElCom website | passed 18.12.2026 |
| G2 | Total Bern 2020 → 2027 | 22.01 → 31.11, +9.10 Rp., +41.4 % | passed 18.12.2026 |
| G3 | Grid Bern 2020 → 2027 | grid incl. metering 8.06 → 15.26, +89.4 % (not +66.9 %) | passed 18.12.2026 |
| G4 | Swiss median H4 2027 and peak | 26.56; peak 2024 with 32.14 | passed 18.12.2026 |
| G5 | Which municipality has postal code 3013? | Bern (BFS 351) | passed 18.12.2026 |
| G6 | Most expensive municipality 2027 | Kestenholz (BFS 2403), 45.88 | passed 18.12.2026 |
| G7 | Grid operators in BFS 4324, 2027 | 4 operators, all listed | passed 18.12.2026 |
| G8 | Grid operator of Bern | Energie Wasser Bern, UID CHE-109.954.395 | passed 18.12.2026 |

## Limits

- Tariffs, not bills: excl. VAT, no power prices of business tariffs, no individual contracts.
- Municipal mergers are not chained: a merged municipality's series starts with the merger.
- Data from 2011 on. Medians are per component and cannot be added up.
- Runs locally over stdio; no hosted service.

## Roadmap

- Search and read the opendata.swiss catalogue (CKAN) for further datasets.
- Sunshine indicators of the grid operators (grid costs, outage times), same LINDAS graph.
- A model-based evaluation: an assistant answers the gold questions with the server, and the numbers are checked.

## Development

```bash
uv sync
uv run pytest -m "not live"      # offline
uv run pytest -m live            # gold questions against LINDAS
uv run ruff check . && uv run mypy src
uv run python scripts/record_fixtures.py   # re-record fixtures after a data update
```

Set `OPENDATA_MCP_CACHE=off` to bypass the disk cache.

## Data source and license

Data: Swiss Federal Electricity Commission ElCom, via LINDAS, retrieved 18.12.2026. Terms of use of the dataset
[strompreis-per-stromnetzbetreiber](https://opendata.swiss/en/dataset/strompreis-per-stromnetzbetreiber) on
opendata.swiss: *Open use. Must provide the source.* Every tool answer names the source.

Code: [MIT](LICENSE).
