from datetime import datetime, timezone

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response

from app.core.config import settings
from app.core.security import InvalidToken, create_access_token, decode_access_token
from app.users.dependencies import get_auth_service, get_current_user, get_denylist
from app.users.exceptions import EmailAlreadyExists
from app.users.models import User
from app.users.repository import InMemoryTokenDenylist
from app.users.schemas import UserLogin, UserRegister, UserResponse
from app.users.service import AuthService

router = APIRouter(prefix="/users", tags=["Users"])


@router.post("/register", status_code=201, response_model=UserResponse)
def register_user(
    data: UserRegister,
    service: AuthService = Depends(get_auth_service),
):
    try:
        return service.register(data.email, data.password)
    except EmailAlreadyExists:
        raise HTTPException(
            status_code=409,
            detail="Użytkownik o tym adresie email już istnieje",
        )


@router.post("/login", response_model=UserResponse)
def login_user(
    data: UserLogin,
    response: Response,
    service: AuthService = Depends(get_auth_service),
):
    user = service.authenticate(data.email, data.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Nieprawidłowy email lub hasło")

    token = create_access_token(user.id, user.role.value)
    response.set_cookie(
        settings.cookie_name,
        token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=int(settings.access_token_ttl.total_seconds()),
    )
    return user


@router.post("/logout", status_code=204)
def logout_user(
    response: Response,
    access_token: str | None = Cookie(default=None, alias=settings.cookie_name),
    denylist: InMemoryTokenDenylist = Depends(get_denylist),
):
    if access_token:
        try:
            claims = decode_access_token(access_token)
            expires_at = datetime.fromtimestamp(claims["exp"], tz=timezone.utc)
            denylist.revoke(claims["jti"], expires_at)
        except InvalidToken:
            pass  # token i tak nieważny, wystarczy usunąć cookie
    response.delete_cookie(settings.cookie_name)


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)):
    return user
