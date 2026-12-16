from datetime import date, datetime

from pydantic import BaseModel, computed_field

from app.companies.activity import profiles_for_pkd


class Address(BaseModel):
    street: str | None = None
    house_number: str | None = None
    apartment_number: str | None = None
    postal_code: str | None = None
    city: str | None = None
    voivodeship: str | None = None
    county: str | None = None
    municipality: str | None = None
    # TERC code of the municipality with its kind, when the registry gives one (CEIDG)
    teryt: str | None = None
    formatted: str | None = None


class Pkd(BaseModel):
    code: str
    description: str | None = None
    primary: bool = False


class CompanyLookupResponse(BaseModel):
    name: str | None = None
    nip: str | None = None
    regon: str | None = None
    krs: str | None = None
    legal_form: str | None = None
    vat_status: str | None = None
    status: str | None = None
    started_on: date | None = None
    address: Address | None = None
    pkd: list[Pkd] = []
    sources: list[str]
    fetched_at: datetime

    @computed_field
    @property
    def activity_profiles(self) -> list[str]:
        """Profiles the registry's PKD suggest, main code first. Derived, so cached lookups get them too."""
        codes = sorted(self.pkd, key=lambda pkd: not pkd.primary)
        return profiles_for_pkd([pkd.code for pkd in codes])
