import pytest

from app.users.exceptions import GoogleAccountConflict, GoogleEmailNotVerified
from app.users.models import Role
from app.users.repository import InMemoryUserRepository
from app.users.service import AuthService


def make_service() -> AuthService:
    return AuthService(InMemoryUserRepository())


def test_new_google_user_is_created_without_password():
    service = make_service()
    user = service.login_with_google("g-1", "Jan@Example.pl", True)

    assert user.email == "jan@example.pl"
    assert user.google_id == "g-1"
    assert user.password_hash is None
    assert user.role == Role.USER


def test_same_google_user_logs_in_again_without_duplicate():
    service = make_service()
    first = service.login_with_google("g-1", "jan@example.pl", True)
    second = service.login_with_google("g-1", "jan@example.pl", True)

    assert second.id == first.id


def test_known_google_user_can_log_in_even_if_email_flag_is_false():
    service = make_service()
    first = service.login_with_google("g-1", "jan@example.pl", True)
    again = service.login_with_google("g-1", "jan@example.pl", False)

    assert again.id == first.id


def test_unverified_email_does_not_create_account():
    service = make_service()
    with pytest.raises(GoogleEmailNotVerified):
        service.login_with_google("g-1", "jan@example.pl", False)

    assert service._repo.get_by_email("jan@example.pl") is None


def test_unverified_email_does_not_link_existing_account():
    service = make_service()
    existing = service.register("jan@example.pl", "haslo12345")

    with pytest.raises(GoogleEmailNotVerified):
        service.login_with_google("g-1", "jan@example.pl", False)

    assert existing.google_id is None
    assert existing.password_hash is not None


def test_google_links_existing_password_account_and_removes_password():
    service = make_service()
    existing = service.register("jan@example.pl", "haslo12345")

    user = service.login_with_google("g-1", "JAN@example.pl", True)

    assert user.id == existing.id
    assert user.google_id == "g-1"
    assert user.password_hash is None
    assert service.authenticate("jan@example.pl", "haslo12345") is None


def test_email_linked_to_different_google_account_is_rejected():
    service = make_service()
    service.login_with_google("g-1", "jan@example.pl", True)

    with pytest.raises(GoogleAccountConflict):
        service.login_with_google("g-2", "jan@example.pl", True)


def test_google_only_account_cannot_log_in_with_password():
    service = make_service()
    service.login_with_google("g-1", "jan@example.pl", True)

    assert service.authenticate("jan@example.pl", "cokolwiek") is None


def test_google_only_account_rejects_the_dummy_password():
    service = make_service()
    service.login_with_google("g-1", "jan@example.pl", True)

    assert service.authenticate("jan@example.pl", "dummy-password") is None


def test_password_login_still_works_for_normal_accounts():
    service = make_service()
    service.register("jan@example.pl", "haslo12345")

    assert service.authenticate("jan@example.pl", "haslo12345") is not None
    assert service.authenticate("jan@example.pl", "zle-haslo") is None
    assert service.authenticate("nie-ma@example.pl", "haslo12345") is None