import httpx

from app.calls.loader_repository import LoaderApiCallRepository
from app.calls.repository import CallRepository, CallSourceUnavailable
from app.core.config import settings

_repository: CallRepository | None = None


def get_call_repository() -> CallRepository:
    """The configured call repository: loader-api today, a search engine later. One shared HTTP client."""
    global _repository
    if _repository is None:
        if not settings.loader_api_url:
            raise CallSourceUnavailable("LOADER_API_URL is not set")
        client = httpx.Client(base_url=settings.loader_api_url, timeout=settings.loader_api_timeout_seconds)
        _repository = LoaderApiCallRepository(client)
    return _repository
