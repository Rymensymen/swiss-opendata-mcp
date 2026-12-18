"""Lookup lists (municipalities, postal codes, grid operators) and local fuzzy search.

The lists are small (about 3'300 municipalities incl. former ones, 5'000 postal-code links,
760 operators) and loaded once per server run, so search never sends free text to SPARQL.
"""

from __future__ import annotations

import asyncio
import difflib
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

from . import queries as q
from .elcom import tail_id
from .errors import InputError, NotFoundError
from .models import Municipality, Operator, Place
from .sparql import SparqlClient

# Exonyms of larger towns (German, French, Italian, English) -> official BFS name.
ALIASES: dict[str, str] = {
    "genf": "Genève",
    "geneva": "Genève",
    "ginevra": "Genève",
    "berne": "Bern",
    "berna": "Bern",
    "bale": "Basel",
    "basle": "Basel",
    "basilea": "Basel",
    "lucerne": "Luzern",
    "lucerna": "Luzern",
    "zurigo": "Zürich",
    "neuenburg": "Neuchâtel",
    "freiburg": "Fribourg",
    "friburgo": "Fribourg",
    "sitten": "Sion",
    "bienne": "Biel/Bienne",
    "biel": "Biel/Bienne",
    "soleure": "Solothurn",
    "schaffhouse": "Schaffhausen",
    "coire": "Chur",
    "coira": "Chur",
    "thoune": "Thun",
    "morat": "Murten",
    "saint gall": "St. Gallen",
    "st gall": "St. Gallen",
    "sankt gallen": "St. Gallen",
}

_UID_RE = re.compile(r"^CHE[-.\s]?\d{3}[.\s]?\d{3}[.\s]?\d{3}$", re.IGNORECASE)


def normalize(text: str) -> str:
    """Casefold, strip accents and punctuation: 'Biel/Bienne' -> 'biel bienne', 'Zürich' -> 'zurich'."""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^0-9a-z]+", " ", no_accents.casefold()).strip()


def normalize_uid(text: str) -> str:
    digits = re.sub(r"\D", "", text)
    return f"CHE-{digits[0:3]}.{digits[3:6]}.{digits[6:9]}"


@dataclass
class OperatorInfo:
    operator: Operator
    url: str | None = None


@dataclass
class Lookup:
    latest_year: int
    municipalities: dict[int, Municipality]
    operators: dict[int, OperatorInfo]
    postal_codes: dict[str, list[int]] = field(default_factory=dict)
    supply: dict[int, list[int]] = field(default_factory=dict)  # bfs -> operator ids, latest year

    def __post_init__(self) -> None:
        self.codes_by_bfs: dict[int, list[str]] = defaultdict(list)
        for plz, numbers in self.postal_codes.items():
            for n in numbers:
                self.codes_by_bfs[n].append(plz)
        for codes in self.codes_by_bfs.values():
            codes.sort()
        self.served_by: dict[int, list[int]] = defaultdict(list)
        for bfs, ops in self.supply.items():
            for op in ops:
                self.served_by[op].append(bfs)
        self._mun_norm = {bfs: normalize(m.name) for bfs, m in self.municipalities.items()}
        self._op_norm = {oid: normalize(o.operator.name) for oid, o in self.operators.items()}
        by_name = {hay: bfs for bfs, hay in self._mun_norm.items() if self.has_current_data(bfs)}
        self._aliases = {
            alias: by_name[normalize(name)] for alias, name in ALIASES.items() if normalize(name) in by_name
        }

    # --- accessors ---------------------------------------------------------------------------

    def municipality(self, bfs: int) -> Municipality:
        if bfs not in self.municipalities:
            raise NotFoundError(f"Unknown BFS number {bfs}. Use search_places to find a municipality.")
        return self.municipalities[bfs]

    def operator(self, operator_id: int, fallback_name: str = "") -> Operator:
        info = self.operators.get(operator_id)
        return info.operator if info else Operator(id=operator_id, name=fallback_name or str(operator_id))

    def has_current_data(self, bfs: int) -> bool:
        return bfs in self.supply

    # --- search ------------------------------------------------------------------------------

    def _score(self, needle: str, hay: str) -> float:
        if not needle or not hay:
            return 0.0
        if hay == needle:
            return 100.0
        if hay.startswith(needle):
            return 90.0
        if any(word.startswith(needle) for word in hay.split()):
            return 80.0
        if needle in hay:
            return 70.0
        ratio = difflib.SequenceMatcher(None, needle, hay).ratio()
        if ratio >= 0.75:
            return 60.0 * ratio
        # compare with words of the same length to catch typos in multi-word names ('Bärn' -> 'Bern')
        best_word = max((difflib.SequenceMatcher(None, needle, w).ratio() for w in hay.split()), default=0.0)
        return 50.0 * best_word if best_word >= 0.75 else 0.0

    def _mun_sort_key(self, bfs: int) -> str:
        m = self.municipalities.get(bfs)
        return m.name if m else str(bfs)

    def _mun_place(self, bfs: int, match: str) -> Place:
        m = self.municipalities[bfs]
        return Place(
            kind="municipality",
            name=m.name,
            bfs=m.bfs,
            canton=m.canton,
            postal_codes=self.codes_by_bfs.get(bfs, [])[:12],
            operators=[self.operator(op) for op in self.supply.get(bfs, [])],
            match=match,
        )

    def _op_place(self, op_id: int, match: str) -> Place:
        info = self.operators[op_id]
        served = sorted(self.served_by.get(op_id, []), key=self._mun_sort_key)
        return Place(
            kind="operator",
            name=info.operator.name,
            operator_id=op_id,
            uid=info.operator.uid,
            municipalities=[self.municipalities[b] for b in served[:10] if b in self.municipalities],
            municipality_count=len(served),
            match=match,
        )

    def search(self, query: str) -> list[Place]:
        """All matches, best first. Municipalities with current tariff data rank above former ones."""
        text = query.strip()
        if not text:
            raise InputError("Empty query: give a municipality name, postal code, BFS number, operator or UID.")
        if len(text) > 100:
            raise InputError("Query too long (max. 100 characters).")
        scored: list[tuple[float, str, Place]] = []
        if text.isdigit():
            number = int(text)
            if len(text) == 4 and text in self.postal_codes:
                for bfs in self.postal_codes[text]:
                    if bfs in self.municipalities:
                        scored.append((95.0, self.municipalities[bfs].name, self._mun_place(bfs, "postal_code")))
            if number in self.municipalities:
                scored.append((100.0, self.municipalities[number].name, self._mun_place(number, "bfs")))
        elif _UID_RE.match(text):
            uid = normalize_uid(text)
            for oid, info in self.operators.items():
                if info.operator.uid == uid:
                    scored.append((100.0, info.operator.name, self._op_place(oid, "uid")))
        else:
            needle = normalize(text)
            if needle in self._aliases:
                bfs = self._aliases[needle]
                scored.append((99.0, self._mun_norm[bfs], self._mun_place(bfs, "name")))
            for bfs, hay in self._mun_norm.items():
                s = self._score(needle, hay)
                if s:
                    bonus = 5.0 if self.has_current_data(bfs) else 0.0
                    scored.append((s + bonus, hay, self._mun_place(bfs, "name")))
            for oid, hay in self._op_norm.items():
                s = self._score(needle, hay)
                if s:
                    bonus = 2.0 if self.served_by.get(oid) else -5.0
                    scored.append((s + bonus - 1.0, hay, self._op_place(oid, "name")))
        scored.sort(key=lambda t: (-t[0], t[1]))
        seen: set[tuple[str, int | None]] = set()
        result = []
        for _, _, place in scored:
            key = (place.kind, place.bfs if place.kind == "municipality" else place.operator_id)
            if key not in seen:
                seen.add(key)
                result.append(place)
        return result

    def resolve_municipality(self, value: str | int) -> Municipality:
        """BFS number or name -> municipality. Ambiguous names raise with candidates."""
        if isinstance(value, int) or (isinstance(value, str) and value.strip().isdigit()):
            return self.municipality(q.validate_bfs(value))
        text = str(value).strip()
        if not text:
            raise InputError("Empty municipality: give a name like 'Bern' or a BFS number like 351.")
        needle = normalize(text)
        exact = [bfs for bfs, hay in self._mun_norm.items() if hay == needle]
        current = [b for b in exact if self.has_current_data(b)]
        if not current and needle in self._aliases:
            return self.municipalities[self._aliases[needle]]
        if len(exact) > 1:
            exact = current or exact
        if len(exact) == 1:
            return self.municipalities[exact[0]]
        candidates = [p for p in self.search(text) if p.kind == "municipality"]
        prefix = [p for p in candidates if p.bfs is not None and self._mun_norm[p.bfs].startswith(needle)]
        if len(exact) == 0 and len(prefix) == 1 and prefix[0].bfs is not None:
            return self.municipalities[prefix[0].bfs]
        if exact:
            pool = [self.municipalities[b] for b in exact]
        else:
            pool = [self.municipalities[p.bfs] for p in candidates[:5] if p.bfs is not None]
        if not pool:
            raise NotFoundError(f"No municipality matches {text!r}. Use search_places to look it up.")
        listing = "; ".join(f"{m.name} (BFS {m.bfs}, {m.canton or '?'})" for m in pool)
        raise InputError(f"{text!r} is ambiguous or not exact. Candidates: {listing}. Pass the BFS number.")


async def load_lookup(client: SparqlClient) -> Lookup:
    years_rows, mun_rows, plz_rows, op_rows = await asyncio.gather(
        client.select(q.static_query("years")),
        client.select(q.static_query("municipalities")),
        client.select(q.static_query("postal_codes")),
        client.select(q.static_query("operators")),
    )
    years = sorted(int(r["period"]) for r in years_rows if r.get("period", "").isdigit())
    if not years:
        raise NotFoundError("LINDAS returned no tariff years; the ElCom cube may have changed.")
    latest = years[-1]
    supply_rows = await client.select(q.supply_year_query(latest))
    return build_lookup(latest, mun_rows, plz_rows, op_rows, supply_rows)


def build_lookup(
    latest_year: int,
    mun_rows: list[dict[str, str]],
    plz_rows: list[dict[str, str]],
    op_rows: list[dict[str, str]],
    supply_rows: list[dict[str, str]],
) -> Lookup:
    municipalities: dict[int, Municipality] = {}
    for r in mun_rows:
        try:
            bfs = int(r["bfs"])
        except (KeyError, ValueError):
            continue
        canton = None
        if r.get("canton"):
            canton = q.CANTON_BY_NUMBER.get(tail_id(r["canton"]))
        prev = municipalities.get(bfs)
        if prev is None or (prev.canton is None and canton is not None):
            municipalities[bfs] = Municipality(bfs=bfs, name=r["name"].strip(), canton=canton)
    postal: dict[str, list[int]] = defaultdict(list)
    for r in plz_rows:
        bfs = tail_id(r["mun"])
        plz = r["plz"].strip()
        if bfs not in postal[plz]:
            postal[plz].append(bfs)
    operators: dict[int, OperatorInfo] = {}
    for r in op_rows:
        oid = tail_id(r["op"])
        uid = r.get("uid") or None
        if oid not in operators or (operators[oid].operator.uid is None and uid):
            operators[oid] = OperatorInfo(Operator(id=oid, name=r["name"].strip(), uid=uid), r.get("url") or None)
    supply: dict[int, list[int]] = defaultdict(list)
    for r in supply_rows:
        bfs, oid = tail_id(r["mun"]), tail_id(r["op"])
        if oid not in supply[bfs]:
            supply[bfs].append(oid)
    for ops in supply.values():
        ops.sort(key=lambda o: operators[o].operator.name if o in operators else str(o))
    return Lookup(latest_year, municipalities, operators, dict(postal), dict(supply))
