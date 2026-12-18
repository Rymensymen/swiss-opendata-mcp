"""MCP protocol level: in-memory client against the real server with fixture playback."""

from __future__ import annotations

from typing import Any

import pytest
from mcp import Client
from mcp.types import TextContent

from swiss_opendata_mcp import server as server_module
from swiss_opendata_mcp.server import create_server
from swiss_opendata_mcp.service import Service

TOOLS = {"search_places", "get_tariff_history", "get_median_tariffs", "compare_tariffs", "rank_municipalities"}


def text_of(result: Any) -> str:
    block = result.content[0]
    assert isinstance(block, TextContent)
    return block.text


async def test_tools_are_listed_with_schemas(service: Service) -> None:
    async with Client(create_server(service)) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    assert set(tools) == TOOLS
    for t in tools.values():
        assert t.description and len(t.description) > 60
        assert t.input_schema["type"] == "object"
        assert t.output_schema is not None, t.name
        assert t.annotations is not None and t.annotations.read_only_hint
    history = tools["get_tariff_history"].input_schema
    assert history["required"] == ["municipality"]
    assert {"category", "product", "from_year", "to_year", "operator"} <= set(history["properties"])


async def test_bern_question_end_to_end(service: Service) -> None:
    async with Client(create_server(service)) as c:
        found = await c.call_tool("search_places", {"query": "Bern"})
        assert not found.is_error
        bfs = found.structured_content["results"][0]["bfs"]
        assert bfs == 351
        r = await c.call_tool("get_tariff_history", {"municipality": str(bfs), "from_year": 2020})
        m = await c.call_tool("get_median_tariffs", {"from_year": 2020})
    assert not r.is_error and not m.is_error
    data = r.structured_content
    (series,) = data["series"]
    first, last = series["years"][0], series["years"][-1]
    assert (first["year"], first["total"], first["grid_incl_metering"]) == (2020, 22.01, 8.06)
    assert (last["year"], last["total"], last["grid_incl_metering"]) == (2027, 31.11, 15.26)
    text = text_of(r)
    assert "| 2027 | 31.11 | 13.45 | 1.81 | 15.26 |" in text
    assert "Break 2026" in text and data["source"] in text
    assert data["data_as_of"] == "2026-12-18"
    assert "| 2020 | 20.71 |" in text_of(m)


@pytest.mark.parametrize(
    ("tool", "args", "message"),
    [
        ("get_tariff_history", {"municipality": "351", "category": "H9"}, "H1-H8"),
        ("get_tariff_history", {"municipality": "351", "from_year": 1999}, "start in 2011"),
        ("get_tariff_history", {"municipality": "351; DROP"}, "search_places"),
        ("get_tariff_history", {"municipality": "Buchs"}, "Candidates"),
        ("rank_municipalities", {"limit": 30}, "between 1 and 25"),
        ("rank_municipalities", {"canton": "XX"}, "canton"),
        ("rank_municipalities", {"year": 2020, "component": "metering"}, "only from 2026"),
        ("compare_tariffs", {"municipalities": ["351"]}, "at least 2"),
        ("compare_tariffs", {"municipalities": [str(i) for i in range(1, 12)]}, "at most 10"),
        ("search_places", {"query": "Bern", "limit": 50}, "between 1 and 20"),
    ],
)
async def test_errors_are_readable(service: Service, tool: str, args: dict[str, Any], message: str) -> None:
    async with Client(create_server(service)) as c:
        r = await c.call_tool(tool, args)
    assert r.is_error
    assert message in text_of(r)


async def test_size_limit_gives_message_not_silent_cut(service: Service, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server_module, "MAX_RESPONSE_TOKENS", 300)
    async with Client(create_server(service)) as c:
        r = await c.call_tool("get_tariff_history", {"municipality": "4324", "from_year": 2011})
    assert r.is_error
    assert "Nothing was cut silently" in text_of(r) and "operator" in text_of(r)


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("get_tariff_history", {"municipality": "4324", "from_year": 2011}),
        ("get_tariff_history", {"municipality": "Bern", "from_year": 2011}),
        ("get_median_tariffs", {}),
        ("rank_municipalities", {}),
        ("compare_tariffs", {"municipalities": ["Bern", "Thun", "Biel/Bienne"]}),
        ("search_places", {"query": "Bern"}),
    ],
)
async def test_largest_answers_fit_the_budget(service: Service, tool: str, args: dict[str, Any]) -> None:
    async with Client(create_server(service)) as c:
        r = await c.call_tool(tool, args)
    assert not r.is_error, text_of(r)


async def test_resources_and_prompt(service: Service) -> None:
    async with Client(create_server(service)) as c:
        uris = {str(r.uri) for r in (await c.list_resources()).resources}
        assert uris == {"elcom://categories", "elcom://components"}
        comp = await c.read_resource("elcom://components")
        prompts = (await c.list_prompts()).prompts
        prompt = await c.get_prompt("analyze_tariff_trend", {"municipality": "Bern", "since": "2020"})
    assert "2026" in comp.contents[0].text and "do not add up" in comp.contents[0].text
    assert [p.name for p in prompts] == ["analyze_tariff_trend"]
    body = prompt.messages[0].content.text
    assert "search_places" in body and "get_median_tariffs" in body and "Bern" in body
