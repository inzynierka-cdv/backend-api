import time
from typing import Any


class TTLCache:
    """Prosty cache w pamieci procesu. Docelowo mozna go zastapic tabela w Postgresie."""

    def __init__(self, ttl_seconds: int, max_items: int = 1000) -> None:
        self._ttl = ttl_seconds
        self._max_items = max_items
        self._data: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        entry = self._data.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at < time.monotonic():
            del self._data[key]
            return None
        return value

    def set(self, key: str, value: Any) -> None:
        if key not in self._data and len(self._data) >= self._max_items:
            # usuwamy najstarszy wpis
            self._data.pop(next(iter(self._data)))
        self._data[key] = (time.monotonic() + self._ttl, value)
