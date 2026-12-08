import os
import time
from collections import deque

import httpx

from app.companies.exceptions import RegistryUnavailable
from app.companies.registry_cache import ABSENT

CEIDG_BASE_URL = os.getenv("CEIDG_API_BASE_URL", "https://dane.biznes.gov.pl/api/ceidg/v3")

# Limity API: 50 zapytan na 3 minuty i 1000 na 60 minut. Zostawiamy zapas.
# Po przekroczeniu pierwszego limitu CEIDG blokuje dostep na 180 s.
_WINDOWS = ((45, 180.0), (900, 3600.0))


class _SlidingWindowLimits:
    """Liczy zapytania w oknach czasowych. Dziala per proces, nie per klucz."""

    def __init__(self, windows=_WINDOWS) -> None:
        self._windows = [(limit, seconds, deque()) for limit, seconds in windows]

    def take(self) -> bool:
        now = time.monotonic()
        for _, seconds, hits in self._windows:
            while hits and now - hits[0] > seconds:
                hits.popleft()
        if any(len(hits) >= limit for limit, _, hits in self._windows):
            return False
        for _, _, hits in self._windows:
            hits.append(now)
        return True


def pick_firm(payload) -> dict | None:
    """Wybiera wpis firmy z odpowiedzi CEIDG.

    Jeden NIP moze miec kilka wpisow (np. po wykresleniu i ponownym zalozeniu
    dzialalnosci), dlatego preferujemy wpis ze statusem AKTYWNY.
    Zwraca None, gdy lista jest pusta. Rzuca ValueError, gdy odpowiedz ma
    nieznany ksztalt (lepiej blad 503 niz falszywe "nie znaleziono").
    """
    if isinstance(payload, list):
        entries = payload
    elif isinstance(payload, dict):
        if "firma" in payload:
            entries = payload["firma"]
        elif "firmy" in payload:
            entries = payload["firmy"]
        elif "nazwa" in payload:
            entries = [payload]
        else:
            raise ValueError("unexpected CEIDG response shape")
    else:
        raise ValueError("unexpected CEIDG response shape")

    if not isinstance(entries, list):
        raise ValueError("unexpected CEIDG response shape")

    firms = [entry for entry in entries if isinstance(entry, dict)]
    if not firms:
        return None
    for firm in firms:
        if str(firm.get("status", "")).upper() == "AKTYWNY":
            return firm
    return firms[0]


class CeidgClient:
    """Klient API CEIDG v3 (Hurtownia Danych), szukanie po NIP lub REGON.

    Bez tokenu klient jest wylaczony (enabled == False), a serwis go pomija.
    """

    def __init__(
        self,
        token: str = "",
        base_url: str = CEIDG_BASE_URL,
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
        cache=None,
    ) -> None:
        token = (token or "").strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        self._token = token
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._transport = transport
        self._limits = _SlidingWindowLimits()
        self._cache = cache

    @property
    def enabled(self) -> bool:
        return bool(self._token)

    async def get_firm(self, kind: str, value: str) -> dict | None:
        """kind: 'nip' albo 'regon'. Zwraca surowy slownik firmy albo None, gdy brak wpisu."""
        if kind not in ("nip", "regon"):
            raise ValueError(f"unsupported kind: {kind}")
        cache_key = f"{kind}:{value}"
        cached = self._read_cache(cache_key)
        if cached is not ABSENT:
            return cached
        if not self.enabled:
            raise RegistryUnavailable("ceidg", "token not configured")
        if not self._limits.take():
            raise RegistryUnavailable("ceidg", "request budget exhausted")

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                response = await client.get(
                    f"{self._base_url}/firma",
                    params={kind: value},
                    headers={"Authorization": f"Bearer {self._token}"},
                )
            if response.status_code in (204, 404):
                self._remember(cache_key, None)
                return None
            if response.status_code in (401, 403):
                raise RegistryUnavailable("ceidg", "token rejected")
            if response.status_code == 429:
                raise RegistryUnavailable("ceidg", "rate limit")
            if response.status_code != 200:
                raise RegistryUnavailable("ceidg", f"HTTP {response.status_code}")
            # przy przerwach serwisowych zdarza sie 200 z HTML zamiast JSON
            firm = pick_firm(response.json())
            self._remember(cache_key, firm)
            return firm
        except httpx.HTTPError as exc:
            raise RegistryUnavailable("ceidg", str(exc)) from exc
        except ValueError as exc:
            raise RegistryUnavailable("ceidg", "invalid response") from exc

    def _read_cache(self, key: str):
        if self._cache is None:
            return ABSENT
        return self._cache.get("ceidg", key)

    def _remember(self, key: str, firm: dict | None) -> None:
        if self._cache is None:
            return
        self._cache.put("ceidg", key, firm)
        if not isinstance(firm, dict):
            return
        owner = firm.get("wlasciciel")
        owner = owner if isinstance(owner, dict) else {}
        for kind in ("nip", "regon"):
            number = owner.get(kind)
            if isinstance(number, str) and number.strip():
                self._cache.put("ceidg", f"{kind}:{number.strip()}", firm)