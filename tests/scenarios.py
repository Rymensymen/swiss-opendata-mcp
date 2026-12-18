"""Tool calls whose LINDAS responses are recorded as fixtures (scripts/record_fixtures.py).

Offline tests may only call the service with these arguments (plus calls that fail before any query).
"""

from __future__ import annotations

from typing import Any

SCENARIOS: list[tuple[str, dict[str, Any]]] = [
    ("search_places", {"query": "3013"}),
    ("search_places", {"query": "Bern"}),
    ("get_tariff_history", {"municipality": 351, "from_year": 2020}),
    ("get_tariff_history", {"municipality": "Bern", "from_year": 2011}),
    ("get_tariff_history", {"municipality": 4324, "from_year": 2027}),
    ("get_tariff_history", {"municipality": 4324, "from_year": 2011}),
    ("get_tariff_history", {"municipality": 295, "from_year": 2019, "to_year": 2021}),
    ("get_tariff_history", {"municipality": 2403}),
    ("get_median_tariffs", {}),
    ("get_median_tariffs", {"from_year": 2020}),
    ("get_median_tariffs", {"scope": "BE", "from_year": 2020}),
    ("compare_tariffs", {"municipalities": ["Bern", "Thun", "Biel/Bienne"]}),
    ("compare_tariffs", {"municipalities": [351, 942], "component": "grid_incl_metering"}),
    ("rank_municipalities", {}),
    ("rank_municipalities", {"canton": "ZH", "order": "asc", "limit": 5}),
]
