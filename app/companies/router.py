from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/companies", tags=["Companies"])

_NOW = datetime.now(timezone.utc).isoformat()

# Public-registry stand-ins so the onboarding form can be tried without GUS/CEIDG.
_DEMOS = {
    "1111111111": {
        "name": "Przykładowa Spółka z o.o.",
        "nip": "1111111111",
        "regon": "123456785",
        "krs": "0000123456",
        "legal_form": "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ",
        "vat_status": "active",
        "status": "active",
        "address": {
            "street": "ul. Testowa",
            "house_number": "1",
            "apartment_number": None,
            "postal_code": "00-001",
            "city": "Warszawa",
            "voivodeship": "mazowieckie",
            "formatted": "ul. Testowa 1, 00-001 Warszawa",
        },
        "pkd": [{"code": "62.01.Z", "description": "Działalność związana z oprogramowaniem", "primary": True}],
        "sources": ["local-demo"],
        "fetched_at": _NOW,
    },
    "2222222222": {
        "name": "Jan Kowalski Usługi IT (przykład)",
        "nip": "2222222222",
        "regon": "987654326",
        "krs": None,
        "legal_form": "OSOBA FIZYCZNA",
        "vat_status": "active",
        "status": "active",
        "address": {
            "street": "ul. Próbna",
            "house_number": "5",
            "apartment_number": None,
            "postal_code": "30-001",
            "city": "Kraków",
            "voivodeship": "małopolskie",
            "formatted": "ul. Próbna 5, 30-001 Kraków",
        },
        "pkd": [{"code": "62.02.Z", "description": "Działalność związana z doradztwem w zakresie informatyki", "primary": True}],
        "sources": ["local-demo"],
        "fetched_at": _NOW,
    },
}


@router.get("/lookup")
def lookup_company(identifier: str = Query(description="NIP lub REGON")):
    digits = "".join(character for character in identifier if character.isdigit())
    company = _DEMOS.get(digits)
    if company is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "company_not_found", "message": "Nie znaleziono firmy"},
        )
    return company
