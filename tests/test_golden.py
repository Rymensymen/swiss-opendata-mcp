"""Gold questions G1-G8: offline against the recorded fixtures, live against LINDAS (marker ``live``)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

from golden import GOLDEN
from swiss_opendata_mcp.cache import DiskCache
from swiss_opendata_mcp.service import Service
from swiss_opendata_mcp.sparql import SparqlClient

Check = Callable[[Service], Awaitable[None]]
IDS = [g.__name__.split("_")[0].upper() for g in GOLDEN]


@pytest.mark.parametrize("check", GOLDEN, ids=IDS)
async def test_golden_offline(check: Check, service: Service) -> None:
    await check(service)


@pytest.fixture(scope="module")
def live_service(tmp_path_factory: pytest.TempPathFactory) -> Service:
    return Service(SparqlClient(cache=DiskCache(tmp_path_factory.mktemp("cache"))))


@pytest.mark.live
@pytest.mark.parametrize("check", GOLDEN, ids=IDS)
async def test_golden_live(check: Check, live_service: Service) -> None:
    await check(live_service)
