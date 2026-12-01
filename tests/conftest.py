import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.users.dependencies import get_auth_service, get_denylist, get_repo
from app.users.repository import InMemoryTokenDenylist, InMemoryUserRepository
from app.users.service import AuthService


@pytest.fixture
def client():
    repo = InMemoryUserRepository()
    denylist = InMemoryTokenDenylist()
    service = AuthService(repo)

    app.dependency_overrides[get_repo] = lambda: repo
    app.dependency_overrides[get_denylist] = lambda: denylist
    app.dependency_overrides[get_auth_service] = lambda: service
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
