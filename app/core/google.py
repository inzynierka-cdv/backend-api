from dataclasses import dataclass

from google.auth.exceptions import TransportError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from app.core.config import settings


class InvalidGoogleToken(Exception):
    """Token jest podrobiony, wygasl, ma zly podpis albo zla grupe odbiorcow."""


class GoogleNotConfigured(Exception):
    """Brak GOOGLE_CLIENT_ID w konfiguracji."""


class GoogleUnavailable(Exception):
    """Nie udalo sie pobrac kluczy Google potrzebnych do sprawdzenia podpisu."""


@dataclass(frozen=True)
class GoogleIdentity:
    google_id: str
    email: str
    email_verified: bool


def identity_from_claims(claims: dict) -> GoogleIdentity:
    google_id = claims.get("sub")
    email = claims.get("email")
    if not google_id or not email:
        raise InvalidGoogleToken("token has no sub or email")
    return GoogleIdentity(
        google_id=str(google_id),
        email=str(email),
        # Google zwraca wartosc logiczna, ale w niektorych odpowiedziach tekst "true"
        email_verified=claims.get("email_verified") in (True, "true"),
    )


def verify_google_id_token(token: str) -> GoogleIdentity:
    client_id = settings.google_client_id
    if not client_id:
        raise GoogleNotConfigured

    try:
        # sprawdza podpis, wystawce (iss), waznosc (exp) i odbiorce (aud == client_id)
        claims = id_token.verify_oauth2_token(
            token, google_requests.Request(), client_id
        )
    except TransportError as exc:
        raise GoogleUnavailable from exc
    except ValueError as exc:
        raise InvalidGoogleToken from exc

    return identity_from_claims(claims)