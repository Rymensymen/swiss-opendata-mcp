"""Query templates, parameter validation and injection attempts."""

from __future__ import annotations

import pytest
import respx

from conftest import query_of
from swiss_opendata_mcp import queries as q
from swiss_opendata_mcp.errors import InputError, OpenDataError
from swiss_opendata_mcp.service import Service

INJECTIONS = [
    "351; DROP",
    "351 } ?s ?p ?o {",
    '351" . ?x ?y ?z',
    "<https://evil.example/>",
    "H4> } UNION { ?s ?p ?o",
]


@pytest.mark.parametrize("value", ["351; DROP", "351 } ?s ?p ?o {", "0", "10000", "-1", "3.5", "", True, None])
def test_bfs_rejects_bad_values(value: object) -> None:
    with pytest.raises(InputError, match="BFS number"):
        q.validate_bfs(value)


def test_bfs_accepts_digits() -> None:
    assert q.validate_bfs("351") == 351
    assert q.validate_bfs(4324) == 4324


@pytest.mark.parametrize("value", ["H9", "C8", "H0", "h", "H4> } UNION { ?s ?p ?o", "H4 ", "X1"])
def test_category_rejects(value: str) -> None:
    if value == "H4 ":
        assert q.validate_category(value) == "H4"  # whitespace is trimmed, nothing else passes
        return
    with pytest.raises(InputError, match="H1-H8"):
        q.validate_category(value)


@pytest.mark.parametrize("value", [1999, 2010, 2101, "2020", 2020.0, True])
def test_year_rejects(value: object) -> None:
    with pytest.raises(InputError, match="year"):
        q.validate_year(value)


def test_year_range_order() -> None:
    with pytest.raises(InputError, match="must not be after"):
        q.validate_year_range(2027, 2020)


@pytest.mark.parametrize("value", ["premium", "standard> } ?s ?p ?o {", ""])
def test_product_rejects(value: str) -> None:
    with pytest.raises(InputError, match="product"):
        q.validate_product(value)


@pytest.mark.parametrize("value", ["XX", "BE }", "Bern", "2"])
def test_canton_rejects(value: str) -> None:
    with pytest.raises(InputError, match="canton"):
        q.validate_canton(value)


def test_iri_guard() -> None:
    with pytest.raises(InputError):
        q.iri("https://ld.admin.ch/municipality/351> . ?s ?p <x")


def test_rendered_query_uses_values_only() -> None:
    text = q.tariff_history_query([351], "H4", "standard", 2020, 2022)
    assert "VALUES ?mun { <https://ld.admin.ch/municipality/351> }" in text
    assert '"2020"^^<http://www.w3.org/2001/XMLSchema#gYear> "2021"' in text
    assert "{{" not in text and "}}" not in text


def test_render_checks_placeholders() -> None:
    with pytest.raises(ValueError, match="missing"):
        q.render("tariff_history", category="x")
    with pytest.raises(ValueError, match="unexpected"):
        q.render("cube_meta", foo="bar")


@pytest.mark.parametrize("text", INJECTIONS)
async def test_search_never_sends_free_text(text: str, service: Service, lindas: respx.Router) -> None:
    await service.search_places(text)
    sent = [query_of(call.request) for call in lindas.calls]
    assert sent, "lookup lists should have been loaded"
    assert all(text not in body for body in sent)


@pytest.mark.parametrize("text", INJECTIONS)
async def test_history_rejects_injection(text: str, service: Service, lindas: respx.Router) -> None:
    with pytest.raises(OpenDataError):
        await service.get_tariff_history(text)
    assert all(text not in query_of(call.request) for call in lindas.calls)
