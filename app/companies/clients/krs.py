import os

import httpx

from app.companies.exceptions import RegistryUnavailable
from app.companies.registry_cache import ABSENT

KRS_BASE_URL = os.getenv("KRS_API_BASE_URL", "https://api-krs.ms.gov.pl/api/krs")


class KrsClient:
    """Klient otwartego API KRS. Wyszukiwanie wylacznie po numerze KRS."""

    def __init__(
        self,
        base_url: str = KRS_BASE_URL,
        timeout: float = 10.0,
        cache=None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._cache = cache
        self._transport = transport

    async def get_current_extract(self, krs_number: str) -> dict | None:
        """Odpis aktualny jako surowy slownik albo None, gdy numeru nie ma w rejestrze."""
        krs = krs_number.strip().zfill(10)
        cache_key = f"krs:{krs}"
        if self._cache is not None:
            cached = self._cache.get("krs", cache_key)
            if cached is not ABSENT:
                return cached
        url = f"{self._base_url}/OdpisAktualny/{krs}"

        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                for register in ("P", "S"):
                    response = await client.get(
                        url, params={"rejestr": register, "format": "json"}
                    )
                    if response.status_code == 404:
                        continue
                    if response.status_code != 200:
                        raise RegistryUnavailable("krs", f"HTTP {response.status_code}")
                    payload = response.json()
                    if self._cache is not None:
                        self._cache.put("krs", cache_key, payload)
                    return payload
        except httpx.HTTPError as exc:
            raise RegistryUnavailable("krs", str(exc)) from exc
        except ValueError as exc:
            raise RegistryUnavailable("krs", "invalid JSON") from exc
        if self._cache is not None:
            self._cache.put("krs", cache_key, None)
        return None
