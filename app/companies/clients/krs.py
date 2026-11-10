import os

import httpx

from app.companies.exceptions import RegistryUnavailable

KRS_BASE_URL = os.getenv("KRS_API_BASE_URL", "https://api-krs.ms.gov.pl/api/krs")


class KrsClient:
    """Klient otwartego API KRS. Wyszukiwanie wylacznie po numerze KRS."""

    def __init__(self, base_url: str = KRS_BASE_URL, timeout: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    async def get_current_extract(self, krs_number: str) -> dict | None:
        """Odpis aktualny jako surowy slownik albo None, gdy numeru nie ma w rejestrze."""
        krs = krs_number.strip().zfill(10)
        url = f"{self._base_url}/OdpisAktualny/{krs}"

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                # P = przedsiebiorcy, S = stowarzyszenia i fundacje
                for register in ("P", "S"):
                    response = await client.get(
                        url, params={"rejestr": register, "format": "json"}
                    )
                    if response.status_code == 404:
                        continue
                    if response.status_code != 200:
                        raise RegistryUnavailable("krs", f"HTTP {response.status_code}")
                    return response.json()
        except httpx.HTTPError as exc:
            raise RegistryUnavailable("krs", str(exc)) from exc
        except ValueError as exc:
            raise RegistryUnavailable("krs", "invalid JSON") from exc
        return None
