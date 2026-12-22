"""Where calls come from, behind one interface.

Today the only real implementation asks loader-api over HTTP (`LoaderApiCallRepository`). A search engine
(Elasticsearch, OpenSearch...) can take its place later by implementing `CallRepository`: the router and the
matching engine only see `CallQuery` in and `CallFacts` out.
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from app.matching.facts import CallFacts

SUPPORT_FORMS = ("GRANT", "LUMP_SUM", "CASCADE_GRANT", "LOAN", "VOUCHER", "OTHER")

# A call open to the whole country (or the whole EU) matches any region filter
NATIONWIDE = frozenset({"country", "eu"})


class CallSourceUnavailable(Exception):
    """The repository cannot answer right now (backend down, timeout, bad response)."""


@dataclass(frozen=True)
class CallQuery:
    """Filters of the calls panel. None or blank means "do not filter"; closed calls are never listed.

    Eligibility is not here: it depends on the company and is computed after the search.
    """

    q: str | None = None
    region: str | None = None
    pkd: str | None = None
    support_form: str | None = None  # one of SUPPORT_FORMS


class CallRepository(Protocol):
    def search(self, query: CallQuery) -> list[CallFacts]:
        """Calls that are not closed and match the query, in no particular order."""
        ...

    def get(self, call_id: str) -> CallFacts | None:
        """One call by id, closed ones included: a saved or shared link must still open."""
        ...

    def aliases(self, call_ids: list[str]) -> dict[str, str]:
        """Of these ids, those whose call was merged into another, mapped to the id it answers under now."""
        ...

    def teryt_units(self, q: str, levels: list[str], voivodeship: str | None, limit: int) -> list[dict]:
        """TERYT units whose name starts with q (the loader's register): {code, name, kind_name, level, voivodeship,
        county}."""
        ...

    def teryt_unit(self, code: str) -> dict | None:
        """One TERYT unit in force by its code, with the keys of teryt_units; None when there is no such unit."""
        ...

    def regional_aid(self, teryt: str, on: date) -> dict[str, float | None] | None:
        """Maximum regional investment aid in a municipality on a day, in % by company size (micro, small, medium,
        large; None: no regional aid there). None when the code is not a municipality the loader knows."""
        ...


_POLISH_TO_ASCII = str.maketrans("ąćęłńóśźż", "acelnoszz")


def fold(value: str) -> str:
    """A place name as people type it: lower case, no Polish diacritics, no leading 'gmina' or 'miasto' (loader-api
    matches the register the same way)."""
    name = re.sub(r"^(?:gmina|gm\.|miasto|m\.)\s+(?=\S)", "", value.strip(), flags=re.IGNORECASE)
    return name.lower().translate(_POLISH_TO_ASCII)


def pkd_prefix(value: str) -> str:
    """'62.01' and '6201' mean the same code."""
    return re.sub(r"[^0-9A-Z]", "", value.upper())


def matches(call: CallFacts, query: CallQuery) -> bool:
    """Reference semantics of CallQuery; every implementation must agree with it."""
    if query.q and query.q.strip() and query.q.strip().lower() not in call.title.lower():
        return False
    if query.region and query.region.strip() and call.regions:
        if query.region.strip().lower() not in call.regions and not NATIONWIDE & set(call.regions):
            return False
    if query.pkd and pkd_prefix(query.pkd) and call.pkd:
        if not any(pkd_prefix(code).startswith(pkd_prefix(query.pkd)) for code in call.pkd):
            return False
    if query.support_form and call.support_form != query.support_form:
        return False
    return True


class InMemoryCallRepository:
    """For tests and local work without loader-api."""

    def __init__(
        self,
        calls: list[CallFacts] | None = None,
        merged: dict[str, str] | None = None,
        aid: dict[str, dict[str, float | None]] | None = None,
        units: list[dict] | None = None,
    ) -> None:
        self.calls = list(calls or [])
        self.merged = dict(merged or {})
        self.aid = dict(aid or {})
        self.units = list(units or [])

    def teryt_units(self, q: str, levels: list[str], voivodeship: str | None, limit: int) -> list[dict]:
        found = [
            unit
            for unit in self.units
            if fold(unit["name"]).startswith(fold(q))
            and (not levels or unit["level"] in levels)
            and (not voivodeship or unit.get("voivodeship") == voivodeship.lower())
        ]
        return found[:limit]

    def teryt_unit(self, code: str) -> dict | None:
        return next((unit for unit in self.units if unit["code"] == code), None)

    def regional_aid(self, teryt: str, on: date) -> dict[str, float | None] | None:
        return self.aid.get(teryt)

    def search(self, query: CallQuery) -> list[CallFacts]:
        return [call for call in self.calls if call.status != "closed" and matches(call, query)]

    def get(self, call_id: str) -> CallFacts | None:
        return next((call for call in self.calls if call.id == call_id), None)

    def aliases(self, call_ids: list[str]) -> dict[str, str]:
        return {call_id: self.merged[call_id] for call_id in call_ids if call_id in self.merged}
