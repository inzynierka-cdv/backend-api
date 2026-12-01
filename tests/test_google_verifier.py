from types import SimpleNamespace

import pytest

from app.core import google as google_module
from app.core.google import (
    GoogleIdentity,
    GoogleNotConfigured,
    GoogleUnavailable,
    InvalidGoogleToken,
    identity_from_claims,
    verify_google_id_token,
)
from google.auth.exceptions import TransportError


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(
        google_module, "settings", SimpleNamespace(google_client_id="client-123")
    )


def test_identity_from_valid_claims():
    identity = identity_from_claims(
        {"sub": "123", "email": "jan@example.com", "email_verified": True}
    )
    assert identity == GoogleIdentity("123", "jan@example.com", True)


def test_email_verified_as_text_true_is_accepted():
    identity = identity_from_claims(
        {"sub": "123", "email": "jan@example.com", "email_verified": "true"}
    )
    assert identity.email_verified is True


@pytest.mark.parametrize("flag", [False, "false", None])
def test_email_not_verified_values(flag):
    identity = identity_from_claims(
        {"sub": "123", "email": "jan@example.com", "email_verified": flag}
    )
    assert identity.email_verified is False


def test_missing_email_flag_means_not_verified():
    identity = identity_from_claims({"sub": "123", "email": "jan@example.com"})
    assert identity.email_verified is False


def test_claims_without_sub_are_rejected():
    with pytest.raises(InvalidGoogleToken):
        identity_from_claims({"email": "jan@example.com", "email_verified": True})


def test_claims_without_email_are_rejected():
    with pytest.raises(InvalidGoogleToken):
        identity_from_claims({"sub": "123", "email_verified": True})


def test_verify_passes_token_and_client_id_to_google_library(configured, monkeypatch):
    calls = []

    def fake_verify(token, request, audience):
        calls.append((token, audience))
        return {"sub": "123", "email": "jan@example.com", "email_verified": True}

    monkeypatch.setattr(google_module.id_token, "verify_oauth2_token", fake_verify)

    identity = verify_google_id_token("some-token")

    assert calls == [("some-token", "client-123")]
    assert identity.google_id == "123"


def test_library_rejection_becomes_invalid_token(configured, monkeypatch):
    def fake_verify(token, request, audience):
        raise ValueError("Token has wrong audience")

    monkeypatch.setattr(google_module.id_token, "verify_oauth2_token", fake_verify)

    with pytest.raises(InvalidGoogleToken):
        verify_google_id_token("some-token")


def test_network_problem_becomes_unavailable(configured, monkeypatch):
    def fake_verify(token, request, audience):
        raise TransportError("no connection")

    monkeypatch.setattr(google_module.id_token, "verify_oauth2_token", fake_verify)

    with pytest.raises(GoogleUnavailable):
        verify_google_id_token("some-token")


def test_missing_client_id_means_not_configured(monkeypatch):
    monkeypatch.setattr(
        google_module, "settings", SimpleNamespace(google_client_id="")
    )

    def must_not_be_called(*args, **kwargs):
        raise AssertionError("library must not be called without client id")

    monkeypatch.setattr(google_module.id_token, "verify_oauth2_token", must_not_be_called)

    with pytest.raises(GoogleNotConfigured):
        verify_google_id_token("some-token")