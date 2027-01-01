from unittest.mock import MagicMock

import pytest

from app.commands.users.refresh_email_verification_command import (
    RefreshEmailVerificationCommand,
)
from app.config import get_settings
from app.middleware.auth.exceptions import AuthUpstreamException


@pytest.fixture()
def provider(monkeypatch):
    """The identity provider's userinfo answer, and no real event publishing."""
    monkeypatch.setattr(
        "app.commands.users.update_user_command.NatsEventPublisher", MagicMock()
    )
    fetch = MagicMock()
    monkeypatch.setattr(
        "app.middleware.auth.user_handler.UserHandler.fetch_user_info_from_oidc",
        lambda self, token: fetch(token),
    )
    return fetch


def _payload(**overrides):
    return {"sub": "provider|1", "iss": get_settings().oidc_issuer, **overrides}


def test_marks_the_user_verified_once_the_provider_says_so(db, setup_user, provider):
    provider.return_value = {"email": setup_user.email.upper(), "email_verified": True}

    user = RefreshEmailVerificationCommand(db).execute(setup_user, "token", _payload())

    assert user.verified is True
    assert user.verified_at is not None
    provider.assert_called_once_with("token")


@pytest.mark.parametrize("answer", [{"email_verified": False}, {}])
def test_stays_unverified_without_the_providers_word(db, setup_user, provider, answer):
    provider.return_value = {"email": setup_user.email, **answer}

    user = RefreshEmailVerificationCommand(db).execute(setup_user, "token", _payload())

    assert not user.verified


def test_another_verified_address_does_not_count(db, setup_user, provider):
    provider.return_value = {"email": "other@example.com", "email_verified": True}

    user = RefreshEmailVerificationCommand(db).execute(setup_user, "token", _payload())

    assert not user.verified


def test_a_provider_failure_keeps_the_user_signed_in(db, setup_user, provider):
    provider.side_effect = AuthUpstreamException("timed out")

    user = RefreshEmailVerificationCommand(db).execute(setup_user, "token", _payload())

    assert user.id == setup_user.id
    assert not user.verified


@pytest.mark.parametrize(
    "payload", [{"sub": "1"}, {"sub": "1", "iss": "https://identies.tessera.com/"}]
)
def test_only_the_providers_own_tokens_are_sent_to_it(
    db, setup_user, provider, payload
):
    RefreshEmailVerificationCommand(db).execute(setup_user, "ak_id.secret", payload)

    provider.assert_not_called()


def test_a_verified_user_costs_no_call(db, setup_user, provider):
    setup_user.verified = True

    RefreshEmailVerificationCommand(db).execute(setup_user, "token", _payload())

    provider.assert_not_called()
