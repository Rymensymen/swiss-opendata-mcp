"""SPARQL templates and parameter validation.

Every value that reaches a query passes through one of the ``validate_*`` functions and is
rendered as an IRI or typed literal inside a ``VALUES`` block. Free text never enters a query.
"""

from __future__ import annotations

import re
from importlib import resources

from .errors import InputError

ELCOM = "https://energy.ld.admin.ch/elcom/electricityprice"
MUNICIPALITY_IRI = "https://ld.admin.ch/municipality/"
CANTON_IRI = "https://ld.admin.ch/canton/"
OPERATOR_IRI = f"{ELCOM}/operator/"
CATEGORY_IRI = f"{ELCOM}/category/"
PRODUCT_IRI = f"{ELCOM}/product/"
XSD_GYEAR = "http://www.w3.org/2001/XMLSchema#gYear"

FIRST_YEAR = 2011
LAST_ALLOWED_YEAR = 2100
PRODUCTS = ("standard", "cheapest")
CATEGORIES = tuple(f"H{i}" for i in range(1, 9)) + tuple(f"C{i}" for i in range(1, 8))
_CATEGORY_RE = re.compile(r"^[HC][1-8]$")

# BFS canton numbers (official order of the Federal Constitution).
CANTONS: dict[str, int] = {
    "ZH": 1, "BE": 2, "LU": 3, "UR": 4, "SZ": 5, "OW": 6, "NW": 7, "GL": 8, "ZG": 9,
    "FR": 10, "SO": 11, "BS": 12, "BL": 13, "SH": 14, "AR": 15, "AI": 16, "SG": 17,
    "GR": 18, "AG": 19, "TG": 20, "TI": 21, "VD": 22, "VS": 23, "NE": 24, "GE": 25, "JU": 26,
}  # fmt: skip
CANTON_BY_NUMBER = {v: k for k, v in CANTONS.items()}


def validate_bfs(value: object) -> int:
    """A BFS municipality number: positive integer, at most 4 digits."""
    if isinstance(value, bool):
        raise InputError(f"Invalid BFS number {value!r}: expected an integer like 351.")
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if not isinstance(value, int) or not 1 <= value <= 9999:
        raise InputError(f"Invalid BFS number {value!r}: expected an integer between 1 and 9999, e.g. 351.")
    return value


def validate_category(value: object) -> str:
    text = str(value).strip().upper()
    if not _CATEGORY_RE.match(text) or text not in CATEGORIES:
        raise InputError(
            f"Invalid category {value!r}: use H1-H8 (households) or C1-C7 (businesses); "
            "see resource elcom://categories."
        )
    return text


def validate_year(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InputError(f"Invalid year {value!r}: expected an integer like 2027.")
    if not FIRST_YEAR <= value <= LAST_ALLOWED_YEAR:
        raise InputError(f"Invalid year {value}: ElCom tariff data start in {FIRST_YEAR}.")
    return value


def validate_year_range(from_year: int, to_year: int) -> tuple[int, int]:
    a, b = validate_year(from_year), validate_year(to_year)
    if a > b:
        raise InputError(f"from_year ({a}) must not be after to_year ({b}).")
    return a, b


def validate_product(value: object) -> str:
    text = str(value).strip().lower()
    if text not in PRODUCTS:
        raise InputError(f"Invalid product {value!r}: use one of {', '.join(PRODUCTS)}.")
    return text


def validate_canton(value: object) -> str:
    text = str(value).strip().upper()
    if text not in CANTONS:
        raise InputError(f"Invalid canton {value!r}: use a two-letter abbreviation such as BE, ZH or GE.")
    return text


def iri(value: str) -> str:
    """Wrap a trusted IRI. Only called with constants plus validated parts."""
    if any(ch in value for ch in '<>"{}|\\^` \n\r\t'):
        raise InputError("Internal error: unsafe IRI.")
    return f"<{value}>"


def gyear(year: int) -> str:
    return f'"{validate_year(year)}"^^<{XSD_GYEAR}>'


def municipality_values(bfs_numbers: list[int]) -> str:
    return " ".join(iri(f"{MUNICIPALITY_IRI}{validate_bfs(n)}") for n in bfs_numbers)


def canton_values(cantons: list[str]) -> str:
    return " ".join(iri(f"{CANTON_IRI}{CANTONS[validate_canton(c)]}") for c in cantons)


def category_value(category: str) -> str:
    return iri(f"{CATEGORY_IRI}{validate_category(category)}")


def product_value(product: str) -> str:
    return iri(f"{PRODUCT_IRI}{validate_product(product)}")


def period_values(from_year: int, to_year: int) -> str:
    a, b = validate_year_range(from_year, to_year)
    return " ".join(gyear(y) for y in range(a, b + 1))


_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def load_template(name: str) -> str:
    pkg = resources.files("swiss_opendata_mcp") / "queries"
    prefixes = (pkg / "_prefixes.rq").read_text(encoding="utf-8")
    body = (pkg / f"{name}.rq").read_text(encoding="utf-8")
    return prefixes + body


def render(name: str, **values: str) -> str:
    """Fill ``{{placeholders}}`` of a template with already rendered VALUES content."""
    text = load_template(name)
    needed = set(_PLACEHOLDER.findall(text))
    missing = needed - values.keys()
    extra = values.keys() - needed
    if missing or extra:
        raise ValueError(f"Template {name}: missing {sorted(missing)}, unexpected {sorted(extra)}")
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], text)


def tariff_history_query(bfs_numbers: list[int], category: str, product: str, from_year: int, to_year: int) -> str:
    return render(
        "tariff_history",
        municipalities=municipality_values(bfs_numbers),
        category=category_value(category),
        product=product_value(product),
        periods=period_values(from_year, to_year),
    )


def tariffs_year_query(year: int, category: str, product: str) -> str:
    return render(
        "tariffs_year",
        category=category_value(category),
        product=product_value(product),
        periods=period_values(year, year),
    )


def median_swiss_query(category: str, product: str, from_year: int, to_year: int) -> str:
    return render(
        "median_swiss",
        category=category_value(category),
        product=product_value(product),
        periods=period_values(from_year, to_year),
    )


def median_canton_query(cantons: list[str], category: str, product: str, from_year: int, to_year: int) -> str:
    return render(
        "median_canton",
        cantons=canton_values(cantons),
        category=category_value(category),
        product=product_value(product),
        periods=period_values(from_year, to_year),
    )


def supply_year_query(year: int) -> str:
    return render("supply_year", periods=period_values(year, year))


def static_query(name: str) -> str:
    return render(name)
