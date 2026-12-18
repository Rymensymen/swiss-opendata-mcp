"""Minimal async SPARQL client for LINDAS: POST, retries, disk cache, readable errors."""

from __future__ import annotations

import asyncio
import functools
import logging
import ssl
from typing import Any

import httpx

from . import __version__
from .cache import DiskCache
from .errors import UpstreamError

ENDPOINT = "https://ld.admin.ch/query"
USER_AGENT = f"swiss-opendata-mcp/{__version__} (+https://github.com/Rymensymen/swiss-opendata-mcp)"
TIMEOUT_SECONDS = 30.0
RETRIES = 2

log = logging.getLogger(__name__)

Binding = dict[str, str]


@functools.cache
def _ssl_context() -> ssl.SSLContext:
    """Built once per process (loading CA files is slow); honours SSL_CERT_FILE like httpx does."""
    return httpx.create_ssl_context()


class SparqlClient:
    def __init__(
        self,
        endpoint: str = ENDPOINT,
        cache: DiskCache | None = None,
        timeout: float = TIMEOUT_SECONDS,
        retries: int = RETRIES,
        backoff: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.cache = cache if cache is not None else DiskCache()
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self._transport = transport

    async def query(self, query: str) -> dict[str, Any]:
        """Run a SELECT query and return the SPARQL JSON result."""
        cached = self.cache.get(query)
        if cached is not None:
            return cached
        data = await self._post(query)
        self.cache.put(query, data)
        return data

    async def select(self, query: str) -> list[Binding]:
        """Run a SELECT query and return rows as ``{variable: value}`` (values as strings)."""
        data = await self.query(query)
        return parse_bindings(data)

    async def _post(self, query: str) -> dict[str, Any]:
        headers = {"Accept": "application/sparql-results+json", "User-Agent": USER_AGENT}
        last_error = "no attempt"
        async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport, verify=_ssl_context()) as client:
            for attempt in range(self.retries + 1):
                try:
                    response = await client.post(self.endpoint, data={"query": query}, headers=headers)
                except httpx.TimeoutException:
                    last_error = f"timeout after {self.timeout:.0f} s"
                except httpx.HTTPError as exc:
                    last_error = f"network error ({type(exc).__name__})"
                else:
                    if response.status_code == 200:
                        try:
                            data: dict[str, Any] = response.json()
                        except ValueError:
                            last_error = "response was not JSON"
                        else:
                            return data
                    elif 400 <= response.status_code < 500 and response.status_code != 429:
                        raise UpstreamError(
                            f"LINDAS rejected the query (HTTP {response.status_code}): {response.text[:300]}"
                        )
                    else:
                        last_error = f"HTTP {response.status_code}"
                if attempt < self.retries:
                    log.info("LINDAS attempt %d failed (%s), retrying", attempt + 1, last_error)
                    await asyncio.sleep(self.backoff * (2**attempt))
        raise UpstreamError(
            f"LINDAS (ld.admin.ch) is not reachable right now: {last_error} after {self.retries + 1} attempts. "
            "Try again in a minute."
        )


def parse_bindings(data: dict[str, Any]) -> list[Binding]:
    try:
        rows = data["results"]["bindings"]
    except (KeyError, TypeError) as exc:
        raise UpstreamError("LINDAS returned an unexpected result format.") from exc
    return [{k: v["value"] for k, v in row.items()} for row in rows]
