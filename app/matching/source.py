"""Where calls come from: the gold marts of loader-api (shared Postgres), or memory in tests."""

from collections import defaultdict
from decimal import Decimal
from typing import Protocol

from fastapi import HTTPException
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.matching.facts import CallFacts, Criterion

SUPPORT_FORMS = {
    "grant": "GRANT",
    "dotacja": "GRANT",
    "lump_sum": "LUMP_SUM",
    "dotacja_ryczaltowa": "LUMP_SUM",
    "cascade_grant": "CASCADE_GRANT",
    "grant_kaskadowy": "CASCADE_GRANT",
    "loan": "LOAN",
    "pozyczka": "LOAN",
    "voucher": "VOUCHER",
    "bon": "VOUCHER",
}

# Only the codes a rule reads. The rest (DEADLINE, REGION, AMOUNT...) already sit in mart_offer columns.
CRITERIA_CODES = ("SIZE", "GROUP", "OWN_CONTRIBUTION")

_CALL_COLUMNS = """
    SELECT offer_id::text AS id,
           COALESCE(NULLIF(btrim(title), ''), 'Nabór bez tytułu') AS title,
           COALESCE(institution, '') AS institution,
           program,
           measure,
           description,
           sources,
           budget_pln,
           status,
           (opens_at AT TIME ZONE 'Europe/Warsaw')::date AS opens_at,
           (closes_at AT TIME ZONE 'Europe/Warsaw')::date AS closes_at,
           approximate_deadline,
           support_form,
           amount_min,
           amount_max,
           COALESCE(NULLIF(btrim(currency::text), ''), 'PLN') AS currency,
           regions,
           pkd,
           themes,
           groups,
           COALESCE(url, '') AS url,
           for_sme,
           dla_sme_pewnosc AS for_sme_origin
    FROM gold.mart_offer
"""

_CALLS_SQL = text(_CALL_COLUMNS + " WHERE status <> 'closed' ORDER BY offer_id")
# One call by id, closed ones included: a saved or shared link must still open
_CALL_SQL = text(_CALL_COLUMNS + " WHERE offer_id::text = :id")

_CRITERIA_SQL = text(
    """
    SELECT offer_id::text AS id, code, operator, value_text, value_num, value_num_to, strictness, confidence
    FROM gold.mart_criterion
    WHERE code = ANY(:codes) AND (CAST(:id AS text) IS NULL OR offer_id::text = :id)
    ORDER BY offer_id, code, operator, value_text NULLS FIRST, value_num NULLS FIRST
    """
)


class CallSource(Protocol):
    def list_calls(self) -> list[CallFacts]: ...

    def get_call(self, call_id: str) -> CallFacts | None: ...


def texts(value: object) -> tuple[str, ...]:
    """Postgres arrays come back as lists; a driver without array support gives '{a,b}'."""
    if value is None:
        return ()
    if isinstance(value, str):
        items = [part.strip().strip('"') for part in value.strip("{}").split(",")]
    else:
        items = [str(item) for item in value]
    return tuple(item for item in items if item)


def money(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def support_form(raw: str | None) -> str:
    return SUPPORT_FORMS.get((raw or "").strip().lower(), "OTHER")


def call_from_row(row, criteria: tuple[Criterion, ...] = ()) -> CallFacts:
    currency = str(row["currency"] or "PLN").upper()
    return CallFacts(
        id=row["id"],
        title=row["title"],
        institution=row["institution"],
        program=row["program"],
        measure=row["measure"],
        description=row["description"],
        sources=texts(row["sources"]),
        budget_pln=money(row["budget_pln"]),
        status=row["status"] or "unknown",
        opens_at=row["opens_at"],
        closes_at=row["closes_at"],
        approximate_deadline=bool(row["approximate_deadline"]),
        support_form=support_form(row["support_form"]),
        amount_min=money(row["amount_min"]),
        amount_max=money(row["amount_max"]),
        currency=currency if currency in {"PLN", "EUR"} else "PLN",
        regions=texts(row["regions"]),
        pkd=texts(row["pkd"]),
        themes=texts(row["themes"]),
        groups=texts(row["groups"]),
        url=row["url"] or "",
        for_sme=row["for_sme"],
        for_sme_origin=row["for_sme_origin"],
        criteria=criteria,
    )


class SqlCallSource:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def list_calls(self) -> list[CallFacts]:
        return self._read(_CALLS_SQL, {}, None)

    def get_call(self, call_id: str) -> CallFacts | None:
        calls = self._read(_CALL_SQL, {"id": call_id}, call_id)
        return calls[0] if calls else None

    def _read(self, statement, params: dict, call_id: str | None) -> list[CallFacts]:
        try:
            with self._engine.connect() as connection:
                rows = connection.execute(statement, params).mappings().all()
                criteria_rows = connection.execute(
                    _CRITERIA_SQL, {"codes": list(CRITERIA_CODES), "id": call_id}
                ).mappings().all()
        except SQLAlchemyError as error:
            raise HTTPException(status_code=503, detail="Nie udało się odczytać naborów") from error

        criteria: dict[str, list[Criterion]] = defaultdict(list)
        for row in criteria_rows:
            criteria[row["id"]].append(
                Criterion(
                    code=row["code"],
                    operator=row["operator"],
                    value_text=row["value_text"],
                    value_num=money(row["value_num"]),
                    value_num_to=money(row["value_num_to"]),
                    strictness=row["strictness"],
                    confidence=row["confidence"],
                )
            )
        return [call_from_row(row, tuple(criteria.get(row["id"], ()))) for row in rows]


class MemoryCallSource:
    def __init__(self, calls: list[CallFacts] | None = None) -> None:
        self.calls = list(calls or [])

    def list_calls(self) -> list[CallFacts]:
        return [call for call in self.calls if call.status != "closed"]

    def get_call(self, call_id: str) -> CallFacts | None:
        return next((call for call in self.calls if call.id == call_id), None)


_source: SqlCallSource | None = None


def get_call_source() -> CallSource:
    global _source
    if settings.loader_database_url is None:
        raise HTTPException(status_code=503, detail="Lista naborów nie jest skonfigurowana")
    if _source is None:
        _source = SqlCallSource(create_engine(settings.loader_database_url, pool_pre_ping=True))
    return _source
