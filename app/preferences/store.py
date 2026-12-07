import uuid
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session, sessionmaker

from app.preferences.models import UserPreferences

_TRI = {"YES", "NO", "UNKNOWN"}


class PreferencesIn(BaseModel):
    projectDescription: str = Field(max_length=2000)
    themes: list[str] = Field(min_length=1)
    projectVoivodeship: str = Field(min_length=1)
    amountMinPln: float | None = Field(default=None, ge=0)
    amountMaxPln: float | None = Field(default=None, ge=0)
    supportForms: list[str] = []
    alreadyStarted: str
    plannedStartDate: str = ""
    ownContributionPercent: float | None = Field(default=None, ge=0, le=100)
    vatRecoverable: str
    otherPublicAidSameCosts: str
    deMinimisLast3YearsEur: float | None = Field(default=None, ge=0)
    inDifficulty: str
    recoveryOrderPending: str
    taxOrZusArrears: str
    sanctionsLinks: str

    @model_validator(mode="after")
    def check(self):
        for name in (
            "alreadyStarted",
            "vatRecoverable",
            "otherPublicAidSameCosts",
            "inDifficulty",
            "recoveryOrderPending",
            "taxOrZusArrears",
            "sanctionsLinks",
        ):
            if getattr(self, name) not in _TRI:
                raise ValueError(f"{name} must be YES, NO or UNKNOWN")
        if (
            self.amountMinPln is not None
            and self.amountMaxPln is not None
            and self.amountMaxPln < self.amountMinPln
        ):
            raise ValueError("Kwota maksymalna jest mniejsza od minimalnej")
        return self


def _num(value: float | Decimal | None) -> float | None:
    if value is None:
        return None
    return float(value)


def to_out(row: UserPreferences) -> PreferencesIn:
    return PreferencesIn(
        projectDescription=row.project_description,
        themes=list(row.themes or []),
        projectVoivodeship=row.project_voivodeship,
        amountMinPln=_num(row.amount_min_pln),
        amountMaxPln=_num(row.amount_max_pln),
        supportForms=list(row.support_forms or []),
        alreadyStarted=row.already_started,
        plannedStartDate=row.planned_start_date,
        ownContributionPercent=_num(row.own_contribution_percent),
        vatRecoverable=row.vat_recoverable,
        otherPublicAidSameCosts=row.other_public_aid_same_costs,
        deMinimisLast3YearsEur=_num(row.de_minimis_last_3_years_eur),
        inDifficulty=row.in_difficulty,
        recoveryOrderPending=row.recovery_order_pending,
        taxOrZusArrears=row.tax_or_zus_arrears,
        sanctionsLinks=row.sanctions_links,
    )


def apply_preferences(row: UserPreferences, data: PreferencesIn) -> None:
    row.project_description = data.projectDescription
    row.themes = list(data.themes)
    row.project_voivodeship = data.projectVoivodeship
    row.amount_min_pln = data.amountMinPln
    row.amount_max_pln = data.amountMaxPln
    row.support_forms = list(data.supportForms)
    row.already_started = data.alreadyStarted
    row.planned_start_date = data.plannedStartDate
    row.own_contribution_percent = data.ownContributionPercent
    row.vat_recoverable = data.vatRecoverable
    row.other_public_aid_same_costs = data.otherPublicAidSameCosts
    row.de_minimis_last_3_years_eur = data.deMinimisLast3YearsEur
    row.in_difficulty = data.inDifficulty
    row.recovery_order_pending = data.recoveryOrderPending
    row.tax_or_zus_arrears = data.taxOrZusArrears
    row.sanctions_links = data.sanctionsLinks


class MemoryPreferencesRepository:
    def __init__(self) -> None:
        self._rows: dict[uuid.UUID, UserPreferences] = {}

    def get(self, user_id: uuid.UUID) -> PreferencesIn | None:
        row = self._rows.get(user_id)
        return None if row is None else to_out(row)

    def upsert(self, user_id: uuid.UUID, data: PreferencesIn) -> PreferencesIn:
        row = self._rows.get(user_id)
        if row is None:
            row = UserPreferences(user_id=user_id, themes=[], support_forms=[])
            self._rows[user_id] = row
        apply_preferences(row, data)
        return to_out(row)


class SqlPreferencesRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def get(self, user_id: uuid.UUID) -> PreferencesIn | None:
        with self._sessions() as session:
            row = session.query(UserPreferences).filter(UserPreferences.user_id == user_id).one_or_none()
            return None if row is None else to_out(row)

    def upsert(self, user_id: uuid.UUID, data: PreferencesIn) -> PreferencesIn:
        with self._sessions() as session:
            row = session.query(UserPreferences).filter(UserPreferences.user_id == user_id).one_or_none()
            if row is None:
                row = UserPreferences(user_id=user_id, themes=[], support_forms=[])
                session.add(row)
            apply_preferences(row, data)
            session.commit()
            session.refresh(row)
            return to_out(row)
