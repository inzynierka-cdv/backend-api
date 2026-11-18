import pytest
from fastapi.testclient import TestClient

from app.core.google import (
    GoogleIdentity,
    GoogleNotConfigured,
    GoogleUnavailable,
    InvalidGoogleToken,
)
from app.main import app
from app.users.dependencies import get_auth_service, get_google_verifier
from app.users.repository import InMemoryUserRepository
from app.users.service import AuthService


@pytest.fixture
def client():
    service = AuthService(InMemoryUserRepository())
    app.dependency_overrides[get_auth_service] = lambda: service
    yield TestClient(app)
    app.dependency_overrides.clear()


def use_verifier(result):
    def verifier(token):
        if isinstance(result, Exception):
            raise result
        return result

    app.dependency_overrides[get_google_verifier] = lambda: verifier


def google_identity(verified=True, email="jan@example.pl", google_id="g-1"):
    return GoogleIdentity(google_id=google_id, email=email, email_verified=verified)


def test_valid_token_creates_user_and_sets_cookie(client):
    use_verifier(google_identity())

    response = client.post("/users/google", json={"id_token": "x"})

    assert response.status_code == 200
    assert response.json()["email"] == "jan@example.pl"
    assert "password" not in response.text
    assert "set-cookie" in response.headers
    assert "httponly" in response.headers["set-cookie"].lower()


def test_invalid_token_gives_401(client):
    use_verifier(InvalidGoogleToken())

    response = client.post("/users/google", json={"id_token": "x"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "invalid_google_token"
    assert "set-cookie" not in response.headers


def test_unverified_email_gives_403(client):
    use_verifier(google_identity(verified=False))

    response = client.post("/users/google", json={"id_token": "x"})

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "google_email_not_verified"
    assert "set-cookie" not in response.headers


def test_google_not_configured_gives_503(client):
    use_verifier(GoogleNotConfigured())

    response = client.post("/users/google", json={"id_token": "x"})

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "google_not_configured"


def test_google_unavailable_gives_503(client):
    use_verifier(GoogleUnavailable())

    response = client.post("/users/google", json={"id_token": "x"})

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "google_unavailable"


def test_email_linked_to_other_google_account_gives_409(client):
    use_verifier(google_identity(google_id="g-1"))
    client.post("/users/google", json={"id_token": "x"})

    use_verifier(google_identity(google_id="g-2"))
    response = client.post("/users/google", json={"id_token": "x"})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "google_account_conflict"


def test_google_login_links_existing_password_account(client):
    client.post(
        "/users/register", json={"email": "jan@example.pl", "password": "haslo12345"}
    )
    use_verifier(google_identity())

    response = client.post("/users/google", json={"id_token": "x"})

    assert response.status_code == 200
    # po polaczeniu z Google haslo przestaje dzialac
    old_login = client.post(
        "/users/login", json={"email": "jan@example.pl", "password": "haslo12345"}
    )
    assert old_login.status_code == 401


def test_empty_token_is_rejected_by_validation(client):
    response = client.post("/users/google", json={"id_token": ""})

    assert response.status_code == 422