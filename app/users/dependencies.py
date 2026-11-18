from uuid import UUID

from fastapi import Cookie, Depends, HTTPException

from app.core.config import settings
from app.core.security import InvalidToken, decode_access_token
from app.users.models import User
from app.users.repository import InMemoryTokenDenylist, InMemoryUserRepository
from app.users.service import AuthService

from app.core.google import verify_google_id_token

_repo = InMemoryUserRepository()
_denylist = InMemoryTokenDenylist()
_service = AuthService(_repo)


def get_repo() -> InMemoryUserRepository:
    return _repo


def get_auth_service() -> AuthService:
    return _service


def get_denylist() -> InMemoryTokenDenylist:
    return _denylist


def get_current_user(
    access_token: str | None = Cookie(default=None, alias=settings.cookie_name),
    denylist: InMemoryTokenDenylist = Depends(get_denylist),
    repo: InMemoryUserRepository = Depends(get_repo),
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
def get_google_verifier():
    return verify_google_id_token