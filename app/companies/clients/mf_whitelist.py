import os
from datetime import datetime, timezone

import httpx

from app.companies.exceptions import RegistryUnavailable

# srodowisko testowe MF: https://wl-test.mf.gov.pl
MF_BASE_URL = os.getenv("MF_WL_BASE_URL", "https://wl-api.mf.gov.pl")

# Oficjalny limit to 100 zapytan search dziennie z jednego IP, a po jego
# przekroczeniu IP jest blokowane do polnocy. Zostawiamy zapas.
DAILY_LIMIT = 90


class _DailyBudget:
    """Licznik zapytan w ciagu doby (UTC). Dziala per proces, nie per IP."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._day = None
        self._used = 0

    def take(self) -> bool:
        today = datetime.now(timezone.utc).date()
        if today != self._day:
            self._day = today
            self._used = 0
        if self._used >= self._limit:
            return False
        self._used += 1
        return True


class WhitelistClient:
    """Klient API Wykazu podatnikow VAT (biala lista), wyszukiwanie po NIP lub REGON."""

    def __init__(
        self,
        base_url: str = MF_BASE_URL,
        timeout: float = 10.0,
        daily_limit: int = DAILY_LIMIT,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._budget = _DailyBudget(daily_limit)

    async def search(self, kind: str, value: str) -> dict | None:
        """kind: 'nip' albo 'regon'. Zwraca slownik 'subject' albo None, gdy brak podmiotu."""
        if kind not in ("nip", "regon"):
            raise ValueError(f"unsupported kind: {kind}")
        if not self._budget.take():
            raise RegistryUnavailable("mf_whitelist", "daily request budget exhausted")

        # data w UTC nigdy nie wyprzedza daty w Polsce, wiec nie wypadnie w przyszlosci
        date_param = datetime.now(timezone.utc).date().isoformat()
        url = f"{self._base_url}/api/search/{kind}/{value}"

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(url, params={"date": date_param})
        except httpx.HTTPError as exc:
            raise RegistryUnavailable("mf_whitelist", str(exc)) from exc

        if response.status_code != 200:
            raise RegistryUnavailable("mf_whitelist", f"HTTP {response.status_code}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise RegistryUnavailable("mf_whitelist", "invalid JSON") from exc

        result = payload.get("result") if isinstance(payload, dict) else None
        subject = result.get("subject") if isinstance(result, dict) else None
        return subject or None
