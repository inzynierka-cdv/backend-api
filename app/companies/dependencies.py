from app.companies.cache import TTLCache
from app.companies.clients.krs import KrsClient
from app.companies.clients.mf_whitelist import WhitelistClient
from app.companies.service import CompanyLookupService

_service = CompanyLookupService(
    whitelist=WhitelistClient(),
    krs=KrsClient(),
    cache=TTLCache(ttl_seconds=24 * 60 * 60),
)


def get_company_service() -> CompanyLookupService:
    return _service
