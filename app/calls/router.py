from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/calls", tags=["Calls"])

_SUPPORT = {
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

_engine = None


def _loader_engine():
    global _engine
    if settings.loader_database_url is None:
        raise HTTPException(status_code=503, detail="Lista naborów nie jest skonfigurowana")
    if _engine is None:
        _engine = create_engine(settings.loader_database_url, pool_pre_ping=True)
    return _engine


class CallOut(BaseModel):
    id: str
    title: str
    institution: str
    supportForm: str
    amountMin: float | None
    amountMax: float | None
    currency: str
    deadline: str
    regions: list[str] | None
    pkd: list[str] | None
    url: str
    eligibility: str


def _texts(value: object) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        items = [part.strip().strip('"') for part in value.strip("{}").split(",") if part.strip()]
    else:
        items = [str(item) for item in value if item]
    return items or None


def _money(value: Decimal | float | None) -> float | None:
    if value is None:
        return None
    return float(value)


def _eligibility(for_sme: bool | None) -> str:
    if for_sme is True:
        return "ELIGIBLE"
    if for_sme is False:
        return "NOT_ELIGIBLE"
    return "MAYBE"


@router.get("", response_model=list[CallOut])
def list_calls(_user: User = Depends(get_current_user)) -> list[CallOut]:
    statement = text(
        """
        SELECT offer_id::text AS id,
               COALESCE(NULLIF(btrim(title), ''), 'Nabór bez tytułu') AS title,
               COALESCE(institution, '') AS institution,
               support_form,
               amount_min,
               amount_max,
               COALESCE(NULLIF(btrim(currency::text), ''), 'PLN') AS currency,
               to_char(closes_at, 'YYYY-MM-DD') AS deadline,
               regions,
               pkd,
               COALESCE(url, '') AS url,
               for_sme
        FROM gold.mart_offer
        ORDER BY closes_at NULLS LAST, offer_id
        LIMIT 300
        """
    )
    try:
        with _loader_engine().connect() as connection:
            rows = connection.execute(statement).mappings().all()
    except HTTPException:
        raise
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="Nie udało się odczytać naborów") from error

    calls: list[CallOut] = []
    for row in rows:
        currency = str(row["currency"] or "PLN").upper()
        form = _SUPPORT.get((row["support_form"] or "").strip().lower(), "OTHER")
        calls.append(
            CallOut(
                id=row["id"],
                title=row["title"],
                institution=row["institution"],
                supportForm=form,
                amountMin=_money(row["amount_min"]),
                amountMax=_money(row["amount_max"]),
                currency=currency if currency in {"PLN", "EUR"} else "PLN",
                deadline=row["deadline"] or "",
                regions=_texts(row["regions"]),
                pkd=_texts(row["pkd"]),
                url=row["url"] or "",
                eligibility=_eligibility(row["for_sme"]),
            )
        )
    return calls
