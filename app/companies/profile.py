import re
import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session, sessionmaker

from app.companies.activity import ActivityProfile
from app.companies.models import UserDetails
from app.companies.size import estimate_size

# "62.01.Z", "6201Z", "62.01": the registries print PKD with or without dots and the section letter
_PKD = re.compile(r"\d{2}(\.?\d{1,2})?(\.?\d)?(\.?[A-Z])?")


class CompanyProfileIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(min_length=1)
    nip: str = Field(min_length=10, max_length=10)
    regon: str = ""
    krs: str = ""
    legalForm: str = Field(min_length=1)
    street: str = Field(min_length=1)
    postalCode: str = Field(min_length=1)
    city: str = Field(min_length=1)
    voivodeship: str = Field(min_length=1)
    pkdMain: str = Field(min_length=1)
    # All PKD codes from the registry lookup; pkdMain is always stored among them
    pkd: list[str] = []
    # Lines of business the company chose; the form suggests them from PKD, the user corrects them
    activityProfiles: list[ActivityProfile] = []
    status: str | None = None
    vatStatus: str | None = None
    sources: list[str] = []
    fetchedAt: datetime | None = None
    startedOn: str = ""
    # TERYT code of the seat's municipality (TERC, 7 digits with the kind of unit); the default place of the project
    seatTeryt: str = Field(default="", pattern=r"^(\d{7})?$")
    employees: float = Field(ge=0)
    turnoverEur: float = Field(ge=0)
    balanceSheetEur: float = Field(ge=0)
    turnoverPrevEur: float = Field(ge=0)
    balancePrevEur: float = Field(ge=0)
    hasLinkedEnterprises: bool
    linkedEnterprisesNote: str = ""

    @field_validator("pkd")
    @classmethod
    def clean_pkd(cls, value: list[str]) -> list[str]:
        # The list comes from the registry, not from a field the user can fix: an odd code is dropped
        # instead of rejecting the whole profile.
        codes = [code.strip().upper() for code in value if code and code.strip()]
        return list(dict.fromkeys(code for code in codes if _PKD.fullmatch(code)))

    @field_validator("activityProfiles")
    @classmethod
    def unique_profiles(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def note_when_linked(self):
        if self.hasLinkedEnterprises and not self.linkedEnterprisesNote.strip():
            raise ValueError("Napisz, kto ma ponad 25%")
        return self


class CompanyProfileOut(CompanyProfileIn):
    sizeCategory: str


def _number(value: float | Decimal) -> float:
    return float(value)


def to_profile(row: UserDetails) -> CompanyProfileOut:
    return CompanyProfileOut(
        name=row.name,
        nip=row.nip,
        regon=row.regon,
        krs=row.krs,
        legalForm=row.legal_form,
        street=row.street,
        postalCode=row.postal_code,
        city=row.city,
        voivodeship=row.voivodeship,
        pkdMain=row.pkd_main,
        pkd=list(row.pkd or []),
        activityProfiles=list(row.activity_profiles or []),
        status=row.status,
        vatStatus=row.vat_status,
        sources=list(row.sources or []),
        fetchedAt=row.fetched_at,
        startedOn=row.started_on or "",
        seatTeryt=row.seat_teryt or "",
        employees=_number(row.employees),
        turnoverEur=_number(row.turnover_eur),
        balanceSheetEur=_number(row.balance_sheet_eur),
        turnoverPrevEur=_number(row.turnover_prev_eur),
        balancePrevEur=_number(row.balance_prev_eur),
        hasLinkedEnterprises=row.has_linked_enterprises,
        linkedEnterprisesNote=row.linked_enterprises_note,
        sizeCategory=row.size_category,
    )


def apply_profile(row: UserDetails, data: CompanyProfileIn) -> None:
    row.name = data.name
    row.nip = data.nip
    row.regon = data.regon
    row.krs = data.krs
    row.legal_form = data.legalForm
    row.status = data.status
    row.vat_status = data.vatStatus
    row.street = data.street
    row.postal_code = data.postalCode
    row.city = data.city
    row.voivodeship = data.voivodeship
    row.pkd_main = data.pkdMain
    row.pkd = list(dict.fromkeys([data.pkdMain.strip().upper(), *data.pkd]))
    row.activity_profiles = list(data.activityProfiles)
    row.sources = list(data.sources)
    row.fetched_at = data.fetchedAt
    row.started_on = data.startedOn or None
    row.seat_teryt = data.seatTeryt
    row.employees = data.employees
    row.turnover_eur = data.turnoverEur
    row.balance_sheet_eur = data.balanceSheetEur
    row.turnover_prev_eur = data.turnoverPrevEur
    row.balance_prev_eur = data.balancePrevEur
    row.has_linked_enterprises = data.hasLinkedEnterprises
    row.linked_enterprises_note = data.linkedEnterprisesNote.strip()
    row.size_category = estimate_size(data.employees, data.turnoverEur, data.balanceSheetEur)


class MemoryProfileRepository:
    def __init__(self) -> None:
        self._rows: dict[uuid.UUID, UserDetails] = {}

    def get(self, user_id: uuid.UUID) -> CompanyProfileOut | None:
        row = self._rows.get(user_id)
        return None if row is None else to_profile(row)

    def upsert(self, user_id: uuid.UUID, data: CompanyProfileIn) -> CompanyProfileOut:
        row = self._rows.get(user_id)
        if row is None:
            row = UserDetails(user_id=user_id)
            self._rows[user_id] = row
        apply_profile(row, data)
        return to_profile(row)

    def delete(self, user_id: uuid.UUID) -> None:
        self._rows.pop(user_id, None)


class SqlProfileRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def get(self, user_id: uuid.UUID) -> CompanyProfileOut | None:
        with self._sessions() as session:
            row = session.query(UserDetails).filter(UserDetails.user_id == user_id).one_or_none()
            return None if row is None else to_profile(row)

    def upsert(self, user_id: uuid.UUID, data: CompanyProfileIn) -> CompanyProfileOut:
        with self._sessions() as session:
            row = session.query(UserDetails).filter(UserDetails.user_id == user_id).one_or_none()
            if row is None:
                row = UserDetails(user_id=user_id)
                session.add(row)
            apply_profile(row, data)
            session.commit()
            session.refresh(row)
            return to_profile(row)

    def delete(self, user_id: uuid.UUID) -> None:
        with self._sessions() as session:
            session.query(UserDetails).filter(UserDetails.user_id == user_id).delete()
            session.commit()
