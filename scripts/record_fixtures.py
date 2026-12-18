"""Record LINDAS responses for the offline tests.

Runs every scenario of tests/scenarios.py against the live endpoint and stores each SPARQL response as
tests/fixtures/<sha256 prefix>.json.gz, plus an index for humans. Run: uv run python scripts/record_fixtures.py
"""

from __future__ import annotations

import asyncio
import gzip
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from golden import GOLDEN  # noqa: E402
from scenarios import SCENARIOS  # noqa: E402
from swiss_opendata_mcp.cache import query_key  # noqa: E402
from swiss_opendata_mcp.service import Service  # noqa: E402
from swiss_opendata_mcp.sparql import SparqlClient  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


class RecordingClient(SparqlClient):
    def __init__(self) -> None:
        super().__init__()
        self.recorded: dict[str, str] = {}

    async def query(self, query: str) -> dict[str, Any]:
        data = await self._post(query)
        key = query_key(query)[:16]
        (FIXTURES / f"{key}.json.gz").write_bytes(
            gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), mtime=0)
        )
        self.recorded[key] = next(line for line in query.splitlines() if line.startswith("#"))
        return data


async def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for old in FIXTURES.glob("*.json.gz"):
        old.unlink()
    client = RecordingClient()
    service = Service(client)
    for tool, kwargs in SCENARIOS:
        await getattr(service, tool)(**kwargs)
        print(f"recorded {tool} {kwargs}")
    for check in GOLDEN:
        await check(service)
        print(f"recorded and passed {check.__name__}")
    index = {"recorded": date.today().isoformat(), "endpoint": client.endpoint, "queries": client.recorded}
    (FIXTURES / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(client.recorded)} responses in {FIXTURES}")


if __name__ == "__main__":
    asyncio.run(main())
