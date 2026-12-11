"""Tests for JWT decoding and claim validation."""

from datetime import UTC, datetime
from typing import Any

import pytest
from joserfc import jwt
from joserfc.errors import (
    BadSignatureError,
    ExpiredTokenError,
    InvalidClaimError,
    MissingClaimError,
)
from joserfc.jwk import KeySet, RSAKey

from quickticket.dependencies.auth.tokens import (
    TokenValidator,
    get_access_claims_registry,
    get_id_claims_registry,
)
from quickticket.oauth import OpenIDProvider
from quickticket.settings import Settings

DISCOVERY = {
    "issuer": "https://idp.example",
    "authorization_endpoint": "https://idp.example/authorize",
    "token_endpoint": "https://idp.example/token",
    "jwks_uri": "https://idp.example/jwks",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
}

CLIENT_ID = "test-client"


@pytest.fixture(scope="module")
def signing_key() -> RSAKey:
    return RSAKey.generate_key(2048, parameters={"kid": "test-key"})


@pytest.fixture(scope="module")
def provider() -> OpenIDProvider:
    return OpenIDProvider(
        client_id=CLIENT_ID,
        client_secret="test-secret",  # noqa: S106
        discovery=DISCOVERY,
    )


@pytest.fixture
async def validator(signing_key: RSAKey, provider: OpenIDProvider) -> TokenValidator:
    settings = Settings(_env_file=None)
    return TokenValidator(
        access_registry=await get_access_claims_registry(settings=settings, provider=provider),
        id_registry=await get_id_claims_registry(settings=settings, provider=provider),
        keys=KeySet([signing_key]),
    )


def now() -> int:
    return int(datetime.now(UTC).timestamp())


def access_claims(
    provider: OpenIDProvider,
    **overrides: Any,  # noqa: ANN401 - test helper accepts arbitrary claim overrides
) -> dict[str, Any]:
    claims: dict[str, Any] = {
        "exp": now() + 300,
        "iat": now(),
        "iss": str(provider.discovery.issuer),
        "sub": "test-sub",
        "typ": "Bearer",
        "azp": CLIENT_ID,
        "scope": "openid email profile",
    }
    claims.update(overrides)
    return claims


def id_claims(
    provider: OpenIDProvider,
    **overrides: Any,  # noqa: ANN401 - test helper accepts arbitrary claim overrides
) -> dict[str, Any]:
    claims: dict[str, Any] = {
        "exp": now() + 300,
        "iat": now(),
        "iss": str(provider.discovery.issuer),
        "sub": "test-sub",
        "typ": "ID",
        "azp": CLIENT_ID,
        "aud": CLIENT_ID,
        "jti": "test-jti",
        "sid": "test-sid",
        "auth_time": now(),
        "at_hash": "test-at-hash",
        "acr": "1",
        "email": "test.user@example.com",
        "email_verified": True,
        "name": "Test User",
        "given_name": "Test",
        "family_name": "User",
        "preferred_username": "testuser",
        "groups": ["admins"],
    }
    claims.update(overrides)
    return claims


def sign(claims: dict[str, Any], key: RSAKey) -> str:
    return jwt.encode({"alg": "RS256", "kid": "test-key"}, claims, key)


async def test_parse_access_token_returns_claims(
    validator: TokenValidator,
    signing_key: RSAKey,
    provider: OpenIDProvider,
) -> None:
    raw = sign(access_claims(provider), signing_key)

    token = validator.parse_access_token(raw)

    assert token.raw == raw
    assert token.claims.sub == "test-sub"
    assert token.claims.azp == CLIENT_ID
    assert token.claims.scope == "openid email profile"


async def test_parse_id_token_returns_claims(
    validator: TokenValidator,
    signing_key: RSAKey,
    provider: OpenIDProvider,
) -> None:
    raw = sign(id_claims(provider), signing_key)

    token = validator.parse_id_token(raw)

    assert token.raw == raw
    assert token.claims.email == "test.user@example.com"
    assert token.claims.groups == ["admins"]


async def test_parse_access_token_rejects_expired_token(
    validator: TokenValidator,
    signing_key: RSAKey,
    provider: OpenIDProvider,
) -> None:
    raw = sign(access_claims(provider, exp=now() - 3600), signing_key)

    with pytest.raises(ExpiredTokenError):
        validator.parse_access_token(raw)


async def test_parse_access_token_rejects_wrong_issuer(
    validator: TokenValidator,
    signing_key: RSAKey,
    provider: OpenIDProvider,
) -> None:
    raw = sign(access_claims(provider, iss="https://attacker.example"), signing_key)

    with pytest.raises(InvalidClaimError):
        validator.parse_access_token(raw)


async def test_parse_access_token_rejects_missing_claim(
    validator: TokenValidator,
    signing_key: RSAKey,
    provider: OpenIDProvider,
) -> None:
    claims = access_claims(provider)
    del claims["azp"]
    raw = sign(claims, signing_key)

    with pytest.raises(MissingClaimError):
        validator.parse_access_token(raw)


async def test_parse_access_token_rejects_bad_signature(
    validator: TokenValidator,
    provider: OpenIDProvider,
) -> None:
    other_key = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
    raw = sign(access_claims(provider), other_key)

    with pytest.raises(BadSignatureError):
        validator.parse_access_token(raw)


async def test_parse_id_token_rejects_unverified_email(
    validator: TokenValidator,
    signing_key: RSAKey,
    provider: OpenIDProvider,
) -> None:
    raw = sign(id_claims(provider, email_verified=False), signing_key)

    with pytest.raises(InvalidClaimError):
        validator.parse_id_token(raw)


async def test_parse_id_token_rejects_wrong_audience(
    validator: TokenValidator,
    signing_key: RSAKey,
    provider: OpenIDProvider,
) -> None:
    raw = sign(id_claims(provider, aud="another-client"), signing_key)

    with pytest.raises(InvalidClaimError):
        validator.parse_id_token(raw)
