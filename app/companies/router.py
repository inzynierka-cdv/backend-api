from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.companies.dependencies import get_company_service, get_profile_repo
from app.companies.exceptions import CompanyNotFound, InvalidIdentifier, RegistryUnavailable
from app.companies.profile import CompanyProfileIn, CompanyProfileOut
from app.companies.schemas import CompanyLookupResponse
from app.companies.service import CompanyLookupService

from app.users.dependencies import get_current_user

router = APIRouter(prefix="/companies", tags=["Companies"])


def _error(status_code: int, code: str, message: str) -> HTTPException:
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


@router.get("/me", response_model=CompanyProfileOut)
def get_my_company(
    user=Depends(get_current_user),
    repo=Depends(get_profile_repo),
):
    profile = repo.get(user.id)
    if profile is None:
        raise _error(404, "profile_not_found", "Nie zapisano jeszcze firmy")
    return profile


@router.put("/me", response_model=CompanyProfileOut)
def save_my_company(
    body: CompanyProfileIn,
    user=Depends(get_current_user),
    repo=Depends(get_profile_repo),
):
    return repo.upsert(user.id, body)


@router.delete("/me", status_code=204)
def delete_my_company(
    user=Depends(get_current_user),
    repo=Depends(get_profile_repo),
) -> Response:
    repo.delete(user.id)
    return Response(status_code=204)
