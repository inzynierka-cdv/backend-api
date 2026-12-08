from datetime import date, datetime

from pydantic import BaseModel


class Address(BaseModel):
    street: str | None = None
    house_number: str | None = None
    apartment_number: str | None = None
    postal_code: str | None = None
    city: str | None = None
    voivodeship: str | None = None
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