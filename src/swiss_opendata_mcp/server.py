"""MCP registration only: tools, resources and the prompt. Logic lives in service.py and elcom.py."""

from __future__ import annotations

import json
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from . import __version__, content, render
from .errors import LimitError, OpenDataError
from .models import Comparison, MedianSeries, Ranking, SearchResult, TariffHistory
from .service import MAX_COMPARE, MAX_RANK, MAX_SEARCH, Service

MAX_RESPONSE_TOKENS = 4000

INSTRUCTIONS = """\
Swiss electricity tariffs from ElCom open data (LINDAS), per municipality and grid operator, 2011 to the
latest published year. Prices are Rp./kWh excluding VAT. Typical flow: search_places to find the BFS number,
then get_tariff_history, and get_median_tariffs for context. From 2026 the metering tariff is reported
separately; compare grid tariffs across 2026 with grid_incl_metering. Always cite the source link.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True, idempotent_hint=True)

Category = Annotated[
    str,
    Field(description="ElCom consumption profile: H1-H8 households, C1-C7 businesses. H4 = 4'500 kWh/year."),
]
Product = Annotated[str, Field(description="'standard' (default tariff) or 'cheapest' (cheapest product, from 2018)")]
ComponentArg = Annotated[
    str,
    Field(
        description="total, grid, metering (from 2026), grid_incl_metering (comparable across 2026), energy, "
        "charges, grid_surcharge"
    ),
]


def estimate_tokens(text: str) -> int:
    """Rough token estimate (about 4 characters per token for this mixed text/JSON output)."""
    return len(text) // 4


def _result(model: BaseModel, markdown: str, hint: str) -> CallToolResult:
    structured = model.model_dump(mode="json")
    wire = json.dumps(structured, ensure_ascii=False, separators=(",", ":"))
    size = estimate_tokens(markdown) + estimate_tokens(wire)
    if size > MAX_RESPONSE_TOKENS:
        error = LimitError(
            f"The answer would be about {size} tokens (limit {MAX_RESPONSE_TOKENS}). {hint} Nothing was cut silently."
        )
        raise ToolError(str(error)) from error
    return CallToolResult(content=[TextContent(type="text", text=markdown)], structured_content=structured)


def _tool_error(exc: OpenDataError) -> ToolError:
    return ToolError(str(exc))


def create_server(service: Service | None = None) -> MCPServer:
    svc = service or Service()
    mcp = MCPServer(
        name="swiss-opendata",
        title="Swiss Open Data: ElCom electricity tariffs",
        instructions=INSTRUCTIONS,
        version=__version__,
        website_url="https://github.com/Rymensymen/swiss-opendata-mcp",
    )

    @mcp.tool(annotations=READ_ONLY)
    async def search_places(
        query: Annotated[str, Field(description="Municipality name, postal code, BFS number, operator name or UID")],
        limit: Annotated[int, Field(description=f"Max. results, 1-{MAX_SEARCH}")] = 10,
    ) -> Annotated[CallToolResult, SearchResult]:
        """Find Swiss municipalities (BFS number, canton, postal codes, current grid operators) or grid
        operators (ElCom id, UID, municipalities served). Use it first to get the BFS number."""
        try:
            r = await svc.search_places(query, limit)
        except OpenDataError as exc:
            raise _tool_error(exc) from exc
        return _result(r, render.search(r), "Lower 'limit'.")

    @mcp.tool(annotations=READ_ONLY)
    async def get_tariff_history(
        municipality: Annotated[str | int, Field(description="BFS number (e.g. '351') or exact name (e.g. 'Bern')")],
        category: Category = "H4",
        product: Product = "standard",
        from_year: Annotated[int | None, Field(description="First year (>= 2011); default: 8 years back")] = None,
        to_year: Annotated[int | None, Field(description="Last year; default: latest published")] = None,
        operator: Annotated[
            str | None, Field(description="Optional: only this grid operator (ElCom id or part of the name)")
        ] = None,
    ) -> Annotated[CallToolResult, TariffHistory]:
        """Electricity tariff time series of one municipality, per grid operator and year: total, grid,
        metering, grid incl. metering, energy, charges, grid surcharge (Rp./kWh excl. VAT), plus the change
        first -> last year. Handles the 2026 break (metering reported separately from 2026)."""
        try:
            r = await svc.get_tariff_history(municipality, category, product, from_year, to_year, operator)
        except OpenDataError as exc:
            raise _tool_error(exc) from exc
        return _result(r, render.history(r), "Use a shorter year range or pick one 'operator'.")

    @mcp.tool(annotations=READ_ONLY)
    async def get_median_tariffs(
        scope: Annotated[str, Field(description="'CH' for Switzerland or a canton abbreviation like 'BE'")] = "CH",
        category: Category = "H4",
        product: Product = "standard",
        from_year: Annotated[int | None, Field(description="First year (>= 2011); default 2011")] = None,
        to_year: Annotated[int | None, Field(description="Last year; default: latest published")] = None,
    ) -> Annotated[CallToolResult, MedianSeries]:
        """Official ElCom median tariffs for Switzerland or one canton, per year and component, with the
        change first -> last year and the peak year. The reference for judging a municipality's tariff."""
        try:
            r = await svc.get_median_tariffs(scope, category, product, from_year, to_year)
        except OpenDataError as exc:
            raise _tool_error(exc) from exc
        return _result(r, render.medians(r), "Use a shorter year range.")

    @mcp.tool(annotations=READ_ONLY)
    async def compare_tariffs(
        municipalities: Annotated[
            list[str | int], Field(description=f"2-{MAX_COMPARE} BFS numbers or exact names", min_length=1)
        ],
        year: Annotated[int | None, Field(description="Tariff year; default: latest published")] = None,
        category: Category = "H4",
        product: Product = "standard",
        component: ComponentArg = "total",
    ) -> Annotated[CallToolResult, Comparison]:
        """Compare 2-10 municipalities in one year: value of one component per municipality and operator,
        rank in Switzerland and in the canton (1 = cheapest), cantonal and Swiss ElCom median."""
        try:
            r = await svc.compare_tariffs(municipalities, year, category, product, component)
        except OpenDataError as exc:
            raise _tool_error(exc) from exc
        return _result(r, render.comparison(r), f"Compare fewer municipalities (max. {MAX_COMPARE}).")

    @mcp.tool(annotations=READ_ONLY)
    async def rank_municipalities(
        year: Annotated[int | None, Field(description="Tariff year; default: latest published")] = None,
        category: Category = "H4",
        product: Product = "standard",
        canton: Annotated[str | None, Field(description="Optional canton abbreviation, e.g. 'BE'")] = None,
        component: ComponentArg = "total",
        order: Annotated[str, Field(description="'desc' = most expensive first, 'asc' = cheapest first")] = "desc",
        limit: Annotated[int, Field(description=f"Rows, 1-{MAX_RANK}")] = 10,
    ) -> Annotated[CallToolResult, Ranking]:
        """Most expensive or cheapest municipalities in Switzerland or one canton for one year, plus the
        distribution (count, min, P10, median, P90, max) over all municipality-operator rows."""
        try:
            r = await svc.rank_municipalities(year, category, product, canton, component, order, limit)
        except OpenDataError as exc:
            raise _tool_error(exc) from exc
        return _result(r, render.ranking(r), "Lower 'limit'.")

    @mcp.resource(
        "elcom://categories",
        name="categories",
        title="ElCom consumption categories",
        description="H1-H8 and C1-C7 consumption profiles (annual consumption, household or business type)",
        mime_type="text/markdown",
    )
    def categories() -> str:
        return content.CATEGORIES_MD

    @mcp.resource(
        "elcom://components",
        name="components",
        title="Tariff components and pitfalls",
        description="What total, grid, metering, energy, charges and grid surcharge mean; the 2026 break; medians",
        mime_type="text/markdown",
    )
    def components() -> str:
        return content.COMPONENTS_MD

    @mcp.prompt(title="Analyze a tariff trend")
    def analyze_tariff_trend(municipality: str, since: str = "2020") -> str:
        """Step-by-step analysis of how electricity tariffs in one municipality developed since a year."""
        return content.analyze_prompt(municipality, since)

    return mcp


def main() -> None:
    create_server().run()


if __name__ == "__main__":
    main()
