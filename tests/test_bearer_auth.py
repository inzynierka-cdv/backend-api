import pytest
from fastapi.testclient import TestClient

from app.core.google import GoogleIdentity
from app.main import app
from app.users.dependencies import (
    get_auth_service,
    get_google_verifier,
    get_repo,
)
from app.users.repository import InMemoryUserRepository
from app.users.service import AuthService


@pytest.fixture
def client():
    repo = InMemoryUserRepository()
    service = AuthService(repo)
    app.dependency_overrides[get_repo] = lambda: repo
    app.dependency_overrides[get_auth_service] = lambda: service
    yield TestClient(app)
    app.dependency_overrides.clear()


def register_and_login(client):
    client.post(
        "/users/register", json={"email": "jan@example.pl", "password": "haslo12345"}
    )
    response = client.post(
        "/users/login", json={"email": "jan@example.pl", "password": "haslo12345"}
    )
    client.cookies.clear()  # od teraz tylko naglowek, bez cookie
    return response


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_login_returns_token_fields_and_user_fields(client):
    body = register_and_login(client).json()

    assert body["email"] == "jan@example.pl"
    assert body["token_type"] == "bearer"
    assert isinstance(body["expires_in"], int) and body["expires_in"] > 0
    assert body["access_token"]


def test_me_works_with_bearer_header_without_cookie(client):
    token = register_and_login(client).json()["access_token"]

    response = client.get("/users/me", headers=bearer(token))

    assert response.status_code == 200
    assert response.json()["email"] == "jan@example.pl"


def test_me_rejects_garbage_bearer_token(client):
    response = client.get("/users/me", headers=bearer("not-a-token"))

    assert response.status_code == 401


def test_me_without_any_token_is_401(client):
    assert client.get("/users/me").status_code == 401


def test_logout_with_bearer_revokes_token(client):
    token = register_and_login(client).json()["access_token"]

    logout = client.post("/users/logout", headers=bearer(token))
    after = client.get("/users/me", headers=bearer(token))

    assert logout.status_code == 204
    assert after.status_code == 401


def test_google_login_returns_token_usable_as_bearer(client):
    identity = GoogleIdentity("g-1", "jan@example.pl", True)
    app.dependency_overrides[get_google_verifier] = lambda: lambda token: identity

    body = client.post("/users/google", json={"id_token": "x"}).json()
    client.cookies.clear()
    response = client.get("/users/me", headers=bearer(body["access_token"]))

    assert body["token_type"] == "bearer"
    assert response.status_code == 200
    assert response.json()["email"] == "jan@example.pl"