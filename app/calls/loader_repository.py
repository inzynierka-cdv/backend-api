"""CallRepository backed by loader-api (`GET /offers`, `GET /offers/{id}`, `GET /offers/aliases`), which serves the gold
marts."""

from datetime import date
from typing import Any

import httpx

from app.calls.repository import SUPPORT_FORMS, CallQuery, CallSourceUnavailable
from app.core.config import settings
from app.matching.facts import CallFacts, Criterion

# Only the codes a rule reads. The rest (DEADLINE, REGION, AMOUNT...) already sit in the offer columns.
CRITERIA_CODES = ("SIZE", "GROUP", "OWN_CONTRIBUTION")
# The loader's confidence for a fact its model quoted from the call's regulamin or criteria
DOCUMENT = "document"


class LoaderApiCallRepository:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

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
    )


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
        approximate_deadline=bool(offer.get("approximate_deadline")),
        support_form=support_form if support_form in SUPPORT_FORMS else "OTHER",
        amount_min=_money(offer.get("amount_min")),
        amount_max=_money(offer.get("amount_max")),
        currency=currency if currency in {"PLN", "EUR"} else "PLN",
        regions=_texts(offer.get("regions")),
        regions_confidence=_bound(offer.get("regions_confidence")),
        pkd=_texts(offer.get("pkd")),
        pkd_confidence=_bound(offer.get("pkd_confidence")),
        activity_profiles=_texts(offer.get("activity_profiles")),
        activity_confidence=offer.get("activity_confidence"),
        themes=_texts(offer.get("themes")),
        groups=_texts(offer.get("groups")),
        url=offer.get("url") or "",
        for_sme=offer.get("for_sme"),
        for_sme_origin=offer.get("for_sme_origin"),
        criteria=tuple(_criterion(c) for c in offer.get("criteria") or ()),
    )
