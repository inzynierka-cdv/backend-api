"""CallRepository backed by loader-api (`GET /offers`, `GET /offers/{id}`, `GET /offers/aliases`), which serves the gold
marts."""

from datetime import date, datetime
from typing import Any

import httpx

from app.calls.repository import SUPPORT_FORMS, CallQuery, CallSourceUnavailable
from app.core.config import settings
from app.matching.facts import Area, CallDocument, CallFacts, Criterion

# Only the codes a rule reads. The rest (DEADLINE, REGION, AMOUNT...) already sit in the offer columns.
CRITERIA_CODES = (
    "SIZE",
    "GROUP",
    "OWN_CONTRIBUTION",
    # From the regulamin and criteria (loader extraction v6)
    "DESIGNATED_APPLICANT",
    "COMPANY_AGE",
    "FISCAL_YEARS",
    "PROJECT_VALUE",
    "AID_BASIS",
    "AID_INTENSITY",
    "AID_INTENSITY_SIZE",
    "SPECIALISATION",
    "CONSORTIUM",
    "CONSORTIUM_PARTNER",
    "RD",
    "PROJECT_START",
    "PROJECT_END",
)
# The loader's confidence for a fact its model quoted from the call's regulamin or criteria
DOCUMENT = "document"
# What ai_fields may say about a field: quoted by the model from the regulamin or the criteria ('document'), read
# from the call's text ('llm'), or guessed from it ('inferred')
AI_KINDS = ("document", "llm", "inferred")


SIZES = ("micro", "small", "medium", "large")
AID_CACHE_SIZE = 5000


class LoaderApiCallRepository:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client
        self._aid: dict[tuple[str, date], dict[str, float | None] | None] = {}

    def search(self, query: CallQuery) -> list[CallFacts]:
        params: dict[str, Any] = {"criteria": list(CRITERIA_CODES)}
        if query.q and query.q.strip():
            params["q"] = query.q.strip()
        if query.region and query.region.strip():
            params["region"] = query.region.strip()
        if query.pkd and query.pkd.strip():
            params["pkd"] = query.pkd.strip()
        if query.support_form:
            params["support_form"] = query.support_form.lower()
        return [call_from_offer(offer) for offer in self._get("/offers", params)]

    def get(self, call_id: str) -> CallFacts | None:
        offer = self._get(f"/offers/{call_id}", {"criteria": list(CRITERIA_CODES)}, missing_ok=True)
        return None if offer is None else call_from_offer(offer)

    def aliases(self, call_ids: list[str]) -> dict[str, str]:
        # The loader merges offers that turn out to be one call and keeps the old ids as aliases
        rows = self._get("/offers/aliases", {"ids": call_ids})
        return {str(row["alias_id"]): str(row["offer_id"]) for row in rows}

    def teryt_units(self, q: str, levels: list[str], voivodeship: str | None, limit: int) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"q": q, "limit": limit}
        if levels:
            params["level"] = levels
        if voivodeship:
            params["voivodeship"] = voivodeship
        return list(self._get("/dictionaries/teryt", params))

    def teryt_unit(self, code: str) -> dict[str, Any] | None:
        unit = self._get(f"/dictionaries/teryt/{code}", {}, missing_ok=True)
        return None if unit is None else dict(unit)

    def regional_aid(self, teryt: str, on: date) -> dict[str, float | None] | None:
        # The aid map changes on fixed days: one answer per municipality and day is enough
        key = (teryt, on)
        if key not in self._aid:
            unit = self._get(f"/dictionaries/teryt/{teryt}", {"on": on.isoformat()}, missing_ok=True)
            aid = None if unit is None else unit.get("aid")
            if len(self._aid) >= AID_CACHE_SIZE:
                self._aid.clear()
            self._aid[key] = None if aid is None else {size: aid.get(size) for size in SIZES}
        return self._aid[key]

    def _get(self, path: str, params: dict[str, Any], missing_ok: bool = False) -> Any:
        try:
            response = self._client.get(path, params=params)
            if missing_ok and response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise CallSourceUnavailable(f"loader-api {path}: {error}") from error


def _money(value: Any) -> float | None:
    return None if value is None else float(value)


def _day(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _texts(value: list[Any] | None) -> tuple[str, ...]:
    return tuple(str(item) for item in value or () if item)


def _bound(confidence: str | None) -> str | None:
    """A fact quoted from the regulamin binds only behind the evaluation gate; until then it counts as read by AI."""
    if confidence == DOCUMENT and not settings.document_facts_hard:
        return "llm"
    return confidence


def _criterion(c: dict[str, Any]) -> Criterion:
    confidence = c.get("confidence") or "column"
    strictness = c.get("strictness") or "hard"
    if confidence == DOCUMENT and not settings.document_facts_hard:
        strictness = "soft"
    return Criterion(
        code=c["code"],
        operator=c["operator"],
        value_text=c.get("value_text"),
        value_num=_money(c.get("value_num")),
        value_num_to=_money(c.get("value_num_to")),
        strictness=strictness,
        confidence=confidence,
        evidence=c.get("evidence"),
        document_url=c.get("document_url"),
    )


def _area(area: dict[str, Any]) -> Area | None:
    if not isinstance(area, dict) or not area.get("name"):
        return None
    return Area(name=str(area["name"]), kind=str(area.get("kind") or "other"), units=_texts(area.get("units")))


def _document(document: dict[str, Any]) -> CallDocument | None:
    if not isinstance(document, dict) or not document.get("url"):
        return None
    return CallDocument(role=str(document.get("role") or ""), title=document.get("title"), url=str(document["url"]))


def call_from_offer(offer: dict[str, Any]) -> CallFacts:
    support_form = (offer.get("support_form") or "").upper()
    currency = (offer.get("currency") or "PLN").strip().upper()
    return CallFacts(
        id=str(offer["offer_id"]),
        title=(offer.get("title") or "").strip() or "Nabór bez tytułu",
        institution=offer.get("institution") or "",
        program=offer.get("program"),
        measure=offer.get("measure"),
        description=offer.get("description"),
        # Only the detail (GET /offers/{id}) carries the page; the list leaves it out
        page_text=offer.get("page_text"),
        page_url=offer.get("page_url"),
        sources=_texts(offer.get("sources")),
        budget_pln=_money(offer.get("budget_pln")),
        status=offer.get("status") or "unknown",
        opens_at=_day(offer.get("opens_on")),
        closes_at=_day(offer.get("closes_on")),
        imported_at=_moment(offer.get("imported_at")),
        approximate_deadline=bool(offer.get("approximate_deadline")),
        support_form=support_form if support_form in SUPPORT_FORMS else "OTHER",
        amount_min=_money(offer.get("amount_min")),
        amount_max=_money(offer.get("amount_max")),
        currency=currency if currency in {"PLN", "EUR"} else "PLN",
        regions=_texts(offer.get("regions")),
        regions_confidence=_bound(offer.get("regions_confidence")),
        pkd=_texts(offer.get("pkd")),
        pkd_confidence=_bound(offer.get("pkd_confidence")),
        pkd_excluded=_texts(offer.get("pkd_excluded")),
        pkd_excluded_confidence=_bound(offer.get("pkd_excluded_confidence")),
        activity_profiles=_texts(offer.get("activity_profiles")),
        activity_confidence=offer.get("activity_confidence"),
        themes=_texts(offer.get("themes")),
        groups=_texts(offer.get("groups")),
        url=offer.get("url") or "",
        for_sme=offer.get("for_sme"),
        for_sme_origin=offer.get("for_sme_origin"),
        ai_fields=tuple(
            (str(name), str(kind)) for name, kind in (offer.get("ai_fields") or {}).items() if kind in AI_KINDS
        ),
        criteria=tuple(_criterion(c) for c in offer.get("criteria") or ()),
        call_code=offer.get("call_code"),
        selection_mode=offer.get("selection_mode"),
        beneficiaries=_texts(offer.get("beneficiaries")),
        beneficiaries_confidence=_bound(offer.get("beneficiaries_confidence")),
        cost_types=_texts(offer.get("cost_types")),
        cost_types_confidence=_bound(offer.get("cost_types_confidence")),
        areas=tuple(area for item in offer.get("areas") or () if (area := _area(item)) is not None),
        areas_confidence=_bound(offer.get("areas_confidence")),
        documents=tuple(doc for item in offer.get("documents") or () if (doc := _document(item)) is not None),
    )
