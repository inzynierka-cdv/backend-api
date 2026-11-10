from fastapi import APIRouter, Depends, HTTPException, Query

from app.companies.dependencies import get_company_service
from app.companies.exceptions import CompanyNotFound, InvalidIdentifier, RegistryUnavailable
from app.companies.schemas import CompanyLookupResponse
from app.companies.service import CompanyLookupService

# UWAGA: dopasuj import do swojego kodu. Chodzi o dependency zwracajace
# zalogowanego uzytkownika (sprawdz app/users/dependencies.py).
from app.users.dependencies import get_current_user

router = APIRouter(prefix="/companies", tags=["Companies"])


def _error(status_code: int, code: str, message: str) -> HTTPException:
    # front mapuje pole "code" na wlasny, polski komunikat
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


@router.get("/lookup", response_model=CompanyLookupResponse)
async def lookup_company(
    identifier: str = Query(..., min_length=9, max_length=20, description="NIP lub REGON"),
    service: CompanyLookupService = Depends(get_company_service),
    _user=Depends(get_current_user),
):
    try:
        return await service.lookup(identifier)
    except InvalidIdentifier:
        raise _error(422, "invalid_identifier", "Invalid NIP or REGON")
    except CompanyNotFound:
        raise _error(404, "company_not_found", "Company not found in registries")
    except RegistryUnavailable:
        raise _error(503, "registry_unavailable", "Registry temporarily unavailable")
