"""Lookup lists and local search (fixtures of the BFS register, postal codes and operators)."""

from __future__ import annotations

import pytest

from swiss_opendata_mcp.errors import InputError, NotFoundError
from swiss_opendata_mcp.lookup import normalize, normalize_uid
from swiss_opendata_mcp.service import Service


def test_normalize() -> None:
    assert normalize("Biel/Bienne") == "biel bienne"
    assert normalize("  Zürich ") == "zurich"
    assert normalize("Genève") == "geneve"
    assert normalize_uid("CHE109954395") == "CHE-109.954.395"


@pytest.mark.parametrize(
    ("value", "bfs"),
    [
        ("Bern", 351),
        (" bern ", 351),
        ("351", 351),
        (351, 351),
        ("Zurich", 261),
        ("Genf", 6621),
        ("Geneva", 6621),
        ("Biel", 371),
        ("Thun", 942),
    ],
)
async def test_resolve_municipality(service: Service, value: str | int, bfs: int) -> None:
    lk = await service.lookup()
    assert lk.resolve_municipality(value).bfs == bfs


async def test_ambiguous_name_lists_candidates(service: Service) -> None:
    lk = await service.lookup()
    with pytest.raises(InputError, match=r"Candidates: .*BFS"):
        lk.resolve_municipality("Buchs")


async def test_unknown_bfs(service: Service) -> None:
    lk = await service.lookup()
    with pytest.raises(NotFoundError, match="Unknown BFS number 9999"):
        lk.resolve_municipality(9999)


async def test_search_operator_by_uid_and_name(service: Service) -> None:
    by_uid = await service.search_places("CHE-109.954.395")
    (op,) = by_uid.results
    assert (op.kind, op.name, op.operator_id) == ("operator", "Energie Wasser Bern", 519)
    assert [m.name for m in op.municipalities] == ["Bern"]
    by_name = await service.search_places("Wasser Bern")
    assert any(p.kind == "operator" and p.operator_id == 519 for p in by_name.results)


async def test_search_bfs_and_limit(service: Service) -> None:
    r = await service.search_places("4324", limit=1)
    assert r.results[0].bfs == 4324 and len(r.results[0].operators) == 4
    many = await service.search_places("Bern", limit=3)
    assert len(many.results) == 3 and many.truncated and many.total_matches > 3


async def test_former_municipality_is_flagged(service: Service) -> None:
    r = await service.search_places("Bibern")
    former = [p for p in r.results if p.kind == "municipality" and not p.operators]
    assert former and any("no tariff data" in n for n in r.notes)
