from datetime import datetime, timezone

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response

from app.core.config import settings
from app.core.google import (
    GoogleNotConfigured,
    GoogleUnavailable,
    InvalidGoogleToken,
)
from app.core.security import InvalidToken, create_access_token, decode_access_token
from app.users.dependencies import (
    get_auth_service,
    get_current_user,
    get_denylist,
    get_google_verifier,
)
from app.users.exceptions import (
    EmailAlreadyExists,
    GoogleAccountConflict,
    GoogleEmailNotVerified,
)
from app.users.models import User
from app.users.repository import InMemoryTokenDenylist
from app.users.schemas import GoogleLogin, UserLogin, UserRegister, UserResponse
from app.users.service import AuthService

router = APIRouter(prefix="/users", tags=["Users"])


def _set_session_cookie(response: Response, user: User) -> None:
    token = create_access_token(user.id, user.role.value)
    response.set_cookie(
        settings.cookie_name,
        token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=int(settings.access_token_ttl.total_seconds()),
    )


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

    _set_session_cookie(response, user)
    return user


@router.post("/google", response_model=UserResponse)
def login_with_google(
    data: GoogleLogin,
    response: Response,
    service: AuthService = Depends(get_auth_service),
    verify_google=Depends(get_google_verifier),
):
    try:
        identity = verify_google(data.id_token)
    except InvalidGoogleToken:
        raise HTTPException(status_code=401, detail={"code": "invalid_google_token"})
    except GoogleNotConfigured:
        raise HTTPException(status_code=503, detail={"code": "google_not_configured"})
    except GoogleUnavailable:
        raise HTTPException(status_code=503, detail={"code": "google_unavailable"})

    try:
        user = service.login_with_google(
            identity.google_id, identity.email, identity.email_verified
        )
    except GoogleEmailNotVerified:
        raise HTTPException(status_code=403, detail={"code": "google_email_not_verified"})
    except GoogleAccountConflict:
        raise HTTPException(status_code=409, detail={"code": "google_account_conflict"})

    _set_session_cookie(response, user)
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
            pass  
    response.delete_cookie(settings.cookie_name)


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)):
    return user