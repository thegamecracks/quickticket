"""Tests for user registration and token refresh helpers."""

from datetime import UTC, datetime
from typing import cast

import pytest
from authlib.integrations.base_client import OAuthError
from joserfc.errors import JoseError

from quickticket.dependencies.auth.tokens import TokenValidator
from quickticket.dependencies.auth.users import (
    OpenIDTokens,
    RegistrationController,
    TokenRefresher,
)
from quickticket.models import OpenIDIdentity
from quickticket.oauth import OAuth2Client, TokenExchangeResponse


def make_identity() -> OpenIDIdentity:
    now = datetime.now(UTC)
    return OpenIDIdentity(
        issuer="https://idp.example",
        sub="test-sub",
        access_token="access-token",  # noqa: S106
        access_token_expiry=now,
        refresh_token="refresh-token",  # noqa: S106
        refresh_token_expiry=now,
        id_token="id-token",  # noqa: S106
    )


def make_refreshed_tokens() -> TokenExchangeResponse:
    return TokenExchangeResponse(
        access_token="access-token-2",  # noqa: S106
        expires_in=300,
        refresh_expires_in=1800,
        refresh_token="refresh-token-2",  # noqa: S106
        token_type="Bearer",  # noqa: S106
        id_token="id-token-2",  # noqa: S106
        scope="openid email profile",
        expires_at=4102444800,
    )


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("access_token", "access token is not set"),
        ("access_token_expiry", "access token expiry is not set"),
        ("refresh_token", "refresh token is not set"),
        ("refresh_token_expiry", "refresh token expiry is not set"),
        ("id_token", "ID token is not set"),
    ],
)
def test_from_identity_requires_every_token_field(field: str, message: str) -> None:
    identity = make_identity()
    setattr(identity, field, None)

    with pytest.raises(ValueError, match=message):
        OpenIDTokens.from_identity(
            identity,
            validator=cast("TokenValidator", object()),
        )


class RecordingRegistration:
    """Record which identities had their tokens cleared."""

    def __init__(self) -> None:
        self.cleared: list[OpenIDIdentity] = []

    def clear_tokens(self, identity: OpenIDIdentity) -> None:
        self.cleared.append(identity)


class FailingOAuthClient:
    """Raise the provider error the refresher must classify."""

    def __init__(self, error: OAuthError) -> None:
        self.error = error
        self.refreshed: list[str] = []

    async def refresh_token(self, refresh_token: str) -> TokenExchangeResponse:
        self.refreshed.append(refresh_token)
        raise self.error


class InvalidTokenOAuthClient:
    """Return tokens the validator then rejects."""

    def __init__(self) -> None:
        self.refreshed: list[str] = []

    async def refresh_token(self, refresh_token: str) -> TokenExchangeResponse:
        self.refreshed.append(refresh_token)
        return make_refreshed_tokens()


class RejectingValidator:
    """Reject every token, as conflicting configuration would."""

    def parse_access_token(self, raw: str) -> object:
        raise JoseError("invalid token")

    def parse_id_token(self, raw: str) -> object:
        raise JoseError("invalid token")


async def test_refresh_clears_tokens_on_provider_error() -> None:
    identity = make_identity()
    registration = RecordingRegistration()
    client = FailingOAuthClient(OAuthError(error="server_error"))

    result = await TokenRefresher().refresh(
        identity,
        validator=cast("TokenValidator", object()),
        client=cast("OAuth2Client", client),
        registration=cast("RegistrationController", registration),
    )

    assert result is None
    assert client.refreshed == ["refresh-token"]
    assert registration.cleared == [identity]


async def test_refresh_returns_none_for_invalid_new_tokens() -> None:
    identity = make_identity()
    registration = RecordingRegistration()
    client = InvalidTokenOAuthClient()

    result = await TokenRefresher().refresh(
        identity,
        validator=cast("TokenValidator", RejectingValidator()),
        client=cast("OAuth2Client", client),
        registration=cast("RegistrationController", registration),
    )

    assert result is None
    assert client.refreshed == ["refresh-token"]
    assert registration.cleared == []
