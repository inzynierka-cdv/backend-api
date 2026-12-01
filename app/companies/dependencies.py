from app.companies.cache import TTLCache
from app.companies.clients.ceidg import CeidgClient
from app.companies.clients.krs import KrsClient
from app.companies.clients.mf_whitelist import WhitelistClient
from app.companies.service import CompanyLookupService
from app.core.config import settings

_service = CompanyLookupService(
    whitelist=WhitelistClient(),
    krs=KrsClient(),
    cache=TTLCache(ttl_seconds=24 * 60 * 60),
    ceidg=CeidgClient(token=settings.ceidg_api_token),
)


def get_company_service() -> CompanyLookupService:
    return _service