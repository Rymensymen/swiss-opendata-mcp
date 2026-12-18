"""Disk cache for SPARQL responses, keyed by SHA-256 of the final query text."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from platformdirs import user_cache_dir

DEFAULT_TTL_SECONDS = 24 * 3600
ENV_SWITCH = "OPENDATA_MCP_CACHE"


def cache_enabled() -> bool:
    return os.environ.get(ENV_SWITCH, "on").strip().lower() not in {"off", "0", "false", "no"}


def query_key(query: str) -> str:
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


class DiskCache:
    def __init__(self, directory: Path | None = None, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        self.directory = directory or Path(user_cache_dir("swiss-opendata-mcp", appauthor=False)) / "sparql"
        self.ttl_seconds = ttl_seconds

    def _path(self, query: str) -> Path:
        return self.directory / f"{query_key(query)}.json"

    def get(self, query: str) -> dict[str, Any] | None:
        if not cache_enabled():
            return None
        path = self._path(query)
        try:
            if time.time() - path.stat().st_mtime > self.ttl_seconds:
                return None
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            return data
        except (OSError, ValueError):
            return None

    def put(self, query: str, data: dict[str, Any]) -> None:
        if not cache_enabled():
            return
        path = self._path(query)
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass  # a cache that cannot write must never break a tool call
