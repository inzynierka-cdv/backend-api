from fastapi import HTTPException

from app.companies.cache import TTLCache
from app.companies.clients.ceidg import CeidgClient
from app.companies.clients.krs import KrsClient
from app.companies.clients.mf_whitelist import WhitelistClient
from app.companies.profile import SqlProfileRepository
from app.companies.registry_cache import SqlRegistryCache
from app.companies.service import CompanyLookupService
from app.core.config import settings
from app.db.session import get_sessionmaker

_registry_cache = SqlRegistryCache(get_sessionmaker())

_service = CompanyLookupService(
    whitelist=WhitelistClient(),
    krs=KrsClient(cache=_registry_cache),
    cache=TTLCache(ttl_seconds=24 * 60 * 60),
    ceidg=CeidgClient(token=settings.ceidg_api_token, cache=_registry_cache),
)


def get_company_service() -> CompanyLookupService:
    return _service


_profile_repo: SqlProfileRepository | None = None


def get_profile_repo() -> SqlProfileRepository:
    global _profile_repo
    if _profile_repo is None:
        sessions = get_sessionmaker()
        if sessions is None:
            raise HTTPException(status_code=503, detail="Baza profilu firmy nie jest skonfigurowana")
        _profile_repo = SqlProfileRepository(sessions)
    return _profile_repo