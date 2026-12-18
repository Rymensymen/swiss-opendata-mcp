"""Offline playback of recorded LINDAS responses (see scripts/record_fixtures.py)."""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from swiss_opendata_mcp.cache import DiskCache, query_key
from swiss_opendata_mcp.service import Service
from swiss_opendata_mcp.sparql import ENDPOINT, SparqlClient

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(query: str) -> dict[str, Any]:
    path = FIXTURES / f"{query_key(query)[:16]}.json.gz"
    if not path.exists():
        first = next((line for line in query.splitlines() if line.startswith("#")), query[:80])
        raise AssertionError(f"No fixture for query {first!r}: add the call to tests/scenarios.py and re-record.")
    data: dict[str, Any] = json.loads(gzip.decompress(path.read_bytes()))
    return data


def query_of(request: httpx.Request) -> str:
    return httpx.QueryParams(request.content.decode("utf-8"))["query"]


@pytest.fixture(autouse=True)
def _no_disk_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENDATA_MCP_CACHE", "off")


@pytest.fixture
def lindas() -> Iterator[respx.Router]:
    """Mock ld.admin.ch: answer every query from the fixtures; a missing fixture fails the test."""
    with respx.mock(assert_all_called=False) as router:

        def playback(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=load_fixture(query_of(request)))

        router.post(ENDPOINT).mock(side_effect=playback)
        yield router


@pytest.fixture
def service(lindas: respx.Router, tmp_path: Path) -> Service:
    return Service(SparqlClient(cache=DiskCache(tmp_path), retries=0))
