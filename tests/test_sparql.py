"""SPARQL client: retries, error translation, User-Agent, disk cache."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from swiss_opendata_mcp.cache import DiskCache
from swiss_opendata_mcp.errors import UpstreamError
from swiss_opendata_mcp.sparql import ENDPOINT, USER_AGENT, SparqlClient, parse_bindings

OK = {"head": {"vars": ["x"]}, "results": {"bindings": [{"x": {"type": "literal", "value": "1"}}]}}


def client(tmp_path: Path, retries: int = 2) -> SparqlClient:
    return SparqlClient(cache=DiskCache(tmp_path), retries=retries, backoff=0)


@respx.mock
async def test_post_with_user_agent_and_form_body(tmp_path: Path) -> None:
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=OK))
    rows = await client(tmp_path).select("SELECT ?x WHERE {}")
    assert rows == [{"x": "1"}]
    request = route.calls.last.request
    assert request.headers["User-Agent"] == USER_AGENT
    assert "urllib" not in USER_AGENT.lower() and "github.com/Rymensymen" in USER_AGENT
    assert request.headers["Accept"] == "application/sparql-results+json"
    assert b"query=SELECT" in request.content


@respx.mock
async def test_retries_then_succeeds(tmp_path: Path) -> None:
    route = respx.post(ENDPOINT).mock(
        side_effect=[httpx.Response(503), httpx.ConnectTimeout("slow"), httpx.Response(200, json=OK)]
    )
    assert await client(tmp_path).select("SELECT 1") == [{"x": "1"}]
    assert route.call_count == 3


@respx.mock
async def test_gives_up_with_readable_error(tmp_path: Path) -> None:
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(502))
    with pytest.raises(UpstreamError, match=r"not reachable right now: HTTP 502 after 3 attempts"):
        await client(tmp_path).select("SELECT 1")
    assert route.call_count == 3


@respx.mock
async def test_client_error_is_not_retried(tmp_path: Path) -> None:
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(400, text="Parse error"))
    with pytest.raises(UpstreamError, match="rejected the query"):
        await client(tmp_path).select("SELEC")
    assert route.call_count == 1


@respx.mock
async def test_disk_cache_hit_and_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    route = respx.post(ENDPOINT).mock(return_value=httpx.Response(200, json=OK))
    monkeypatch.setenv("OPENDATA_MCP_CACHE", "on")
    c = client(tmp_path)
    await c.select("SELECT 1")
    await c.select("SELECT 1")
    assert route.call_count == 1
    assert len(list(tmp_path.glob("*.json"))) == 1
    monkeypatch.setenv("OPENDATA_MCP_CACHE", "off")
    await c.select("SELECT 1")
    assert route.call_count == 2


def test_cache_expires(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENDATA_MCP_CACHE", "on")
    cache = DiskCache(tmp_path, ttl_seconds=0)
    cache.put("q", OK)
    assert cache.get("q") is None
    assert DiskCache(tmp_path).get("q") == OK


def test_parse_bindings_rejects_garbage() -> None:
    with pytest.raises(UpstreamError):
        parse_bindings({"boolean": True})
