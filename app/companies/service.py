from datetime import datetime, timezone

from app.companies.cache import TTLCache
from app.companies.clients.ceidg import CeidgClient
from app.companies.clients.krs import KrsClient
from app.companies.clients.mf_whitelist import WhitelistClient
from app.companies.exceptions import CompanyNotFound, RegistryUnavailable
from app.companies.mappers import (
    map_ceidg_firm,
    map_krs_extract,
    map_whitelist_subject,
    merge_company,
)
from app.companies.schemas import CompanyLookupResponse
from app.companies.validators import parse_identifier


class CompanyLookupService:
    def __init__(
        self,
        whitelist: WhitelistClient,
        krs: KrsClient,
        cache: TTLCache,
        ceidg: CeidgClient | None = None,
    ) -> None:
        self._whitelist = whitelist
        self._krs = krs
        self._cache = cache
        self._ceidg = ceidg

    @property
    def _ceidg_enabled(self) -> bool:
        return self._ceidg is not None and self._ceidg.enabled

    async def lookup(self, raw_identifier: str) -> CompanyLookupResponse:
        kind, value = parse_identifier(raw_identifier)  # InvalidIdentifier przy bledzie

        cache_key = f"{kind}:{value}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        subject = await self._whitelist.search(kind, value)

        whitelist_data = None
        krs_data = None
        ceidg_data = None
        sources: list[str] = []
        incomplete = False  # niepelnych danych (blad rejestru) nie zapisujemy w cache

        if subject is not None:
            whitelist_data = map_whitelist_subject(subject)
            sources.append("mf_whitelist")

            if whitelist_data["krs"]:
                try:
                    extract = await self._krs.get_current_extract(whitelist_data["krs"])
                except RegistryUnavailable:
                    # degradacja: zwracamy to, co mamy z bialej listy
                    extract = None
                    incomplete = True
                if extract:
                    krs_data = map_krs_extract(extract)
                    sources.append("krs")
            elif self._ceidg_enabled:
                # bez numeru KRS to zwykle jednoosobowa dzialalnosc, szukamy w CEIDG
                lookup_kind, lookup_value = (
                    ("nip", whitelist_data["nip"]) if whitelist_data["nip"] else (kind, value)
                )
                try:
                    firm = await self._ceidg.get_firm(lookup_kind, lookup_value)
                except RegistryUnavailable:
                    firm = None
                    incomplete = True
                if firm:
                    ceidg_data = map_ceidg_firm(firm)
                    sources.append("ceidg")
        else:
            # brak na bialej liscie: firma moze nie byc platnikiem VAT, ale byc w CEIDG
            if not self._ceidg_enabled:
                raise CompanyNotFound(value)
            firm = await self._ceidg.get_firm(kind, value)  # RegistryUnavailable -> 503
            if firm is None:
                raise CompanyNotFound(value)
            ceidg_data = map_ceidg_firm(firm)
            sources.append("ceidg")

        result = CompanyLookupResponse(
            **merge_company(whitelist_data, krs_data, ceidg_data),
            sources=sources,
            fetched_at=datetime.now(timezone.utc),
        )

        if not incomplete:
            self._cache.set(cache_key, result)
        return result