from datetime import datetime, timezone

from app.companies.cache import TTLCache
from app.companies.clients.krs import KrsClient
from app.companies.clients.mf_whitelist import WhitelistClient
from app.companies.exceptions import CompanyNotFound, RegistryUnavailable
from app.companies.mappers import map_krs_extract, map_whitelist_subject, merge_company
from app.companies.schemas import CompanyLookupResponse
from app.companies.validators import parse_identifier


class CompanyLookupService:
    def __init__(self, whitelist: WhitelistClient, krs: KrsClient, cache: TTLCache) -> None:
        self._whitelist = whitelist
        self._krs = krs
        self._cache = cache

    async def lookup(self, raw_identifier: str) -> CompanyLookupResponse:
        kind, value = parse_identifier(raw_identifier)  # InvalidIdentifier przy bledzie

        cache_key = f"{kind}:{value}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        subject = await self._whitelist.search(kind, value)
        if subject is None:
            raise CompanyNotFound(value)

        whitelist_data = map_whitelist_subject(subject)
        sources = ["mf_whitelist"]
        krs_data = None
        krs_failed = False

        if whitelist_data["krs"]:
            try:
                extract = await self._krs.get_current_extract(whitelist_data["krs"])
            except RegistryUnavailable:
                # degradacja: zwracamy to, co mamy z bialej listy
                extract = None
                krs_failed = True
            if extract:
                krs_data = map_krs_extract(extract)
                sources.append("krs")

        result = CompanyLookupResponse(
            **merge_company(whitelist_data, krs_data),
            sources=sources,
            fetched_at=datetime.now(timezone.utc),
        )

        # niepelnych danych (blad KRS) nie zapisujemy w cache
        if not krs_failed:
            self._cache.set(cache_key, result)
        return result
