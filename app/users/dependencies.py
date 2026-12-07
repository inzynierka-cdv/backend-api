from uuid import UUID

from fastapi import Cookie, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.core.google import verify_google_id_token
from app.core.security import InvalidToken, decode_access_token
from app.db.session import get_sessionmaker
from app.users.models import User
from app.users.repository import InMemoryTokenDenylist, InMemoryUserRepository, SqlUserRepository
from app.users.service import AuthService

_sessions = get_sessionmaker()
_repo: InMemoryUserRepository | SqlUserRepository = (
    SqlUserRepository(_sessions) if _sessions is not None else InMemoryUserRepository()
)
_denylist = InMemoryTokenDenylist()
_service = AuthService(_repo)

bearer_scheme = HTTPBearer(auto_error=False)


def get_repo() -> InMemoryUserRepository | SqlUserRepository:
    return _repo


def get_auth_service() -> AuthService:
    return _service


def get_denylist() -> InMemoryTokenDenylist:
    return _denylist


def get_google_verifier():
    return verify_google_id_token


def get_token(
    bearer: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    cookie_token: str | None = Cookie(default=None, alias=settings.cookie_name),
) -> str | None:
    """Token z naglowka Authorization: Bearer ma pierwszenstwo przed cookie."""
    if bearer is not None:
        return bearer.credentials
    return cookie_token


def get_current_user(
    access_token: str | None = Depends(get_token),
    denylist: InMemoryTokenDenylist = Depends(get_denylist),
    repo: InMemoryUserRepository | SqlUserRepository = Depends(get_repo),
) -> User:
    unauthorized = HTTPException(status_code=401, detail="Brak aktywnej sesji")

    if not access_token:
        raise unauthorized
    try:
        claims = decode_access_token(access_token)
        user_id = UUID(claims["sub"])
    except (InvalidToken, ValueError):
        raise unauthorized
    if denylist.is_revoked(claims["jti"]):
        raise unauthorized

    user = repo.get_by_id(user_id)
    if user is None:
        raise unauthorized
    return user