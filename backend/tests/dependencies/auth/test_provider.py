"""Tests for the OpenID provider dependencies.

Covers fetching and caching the provider's discovery document: the request it
sends, the cache key it is stored under, and how a provider that is
unreachable or returns malformed metadata surfaces.

"""

from typing import Any

import httpx2
import pytest
from fastapi import HTTPException

from quickticket.cache import cache_key
from quickticket.dependencies.auth.provider import (
    get_openid_provider,
    get_openid_provider_jwks,
)
from quickticket.oauth import OpenIDProvider
from quickticket.settings import OpenIDSettings, Settings
from tests.fixtures.cache import MakeCache
from tests.fixtures.http import HttpHandler

DISCOVERY: dict[str, Any] = {
    "issuer": "https://idp.example",
    "authorization_endpoint": "https://idp.example/authorize",
    "token_endpoint": "https://idp.example/token",
    "jwks_uri": "https://idp.example/jwks",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
}
"""Discovery document for a provider that never needs to be contacted."""

JWKS: dict[str, Any] = {
    "keys": [
        {
            "kty": "RSA",
            "kid": "test-key",
            "use": "sig",
            "alg": "RS256",
            "n": (
                "2gV6LrS4g6mLcSpXV2TNmKGEqvsA2GMwzEV97xZ8_AIutl_DJ51a2-VGlEGVUScWlT8jiWksrtg"
                "Er43teA_6YfItgjbm-LhvDwWNamR3YTE1f3qcEUGdSHEeGvXT5OnL69_nSOe-ijlCqY7zpLkde571v"
                "st6ZrF86YH-2Kw1TuyfgX3dQdQr78gfyxmVUEkvomXsyN7M17fsOtuYws5NVZtHsE12N4CGKPvgTuf"
                "bZJo0LC9NOHqzPE5-7LsIPYQpl_DpWFVeJontGzAxGL7d_b_cQQiF-rpUg5MLZ3cNkPXtCizGKVpO"
                "FsKSnUYgo6iqChPwaDJmjyr7dpcTMkrmUQ"
            ),
            "e": "AQAB",
        },
    ],
}
"""Signing keys for a provider that never needs to be contacted."""


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        openid=OpenIDSettings(
            client_id="test-client",
            client_secret="test-secret",  # noqa: S106
            discovery_url="https://idp.example/.well-known/openid-configuration",
        ),
    )


def make_http(handler: HttpHandler) -> tuple[httpx2.AsyncClient, list[httpx2.Request]]:
    """Return a client answering through the handler, and its recorded requests."""
    requests: list[httpx2.Request] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return handler(request)

    return httpx2.AsyncClient(transport=httpx2.MockTransport(record)), requests


def discovery_key(settings: Settings) -> str:
    assert settings.openid is not None
    return cache_key("openid", str(settings.openid.discovery_url), "discovery")


def jwks_key(settings: Settings) -> str:
    assert settings.openid is not None
    return cache_key("openid", str(settings.openid.discovery_url), "jwks")


def make_provider(settings: Settings) -> OpenIDProvider:
    openid = settings.openid
    assert openid is not None
    return OpenIDProvider(
        client_id=openid.client_id,
        client_secret=openid.client_secret,
        discovery=DISCOVERY,
    )


async def test_get_openid_provider_fetches_and_caches_discovery(
    settings: Settings,
    make_cache: MakeCache,
) -> None:
    http, requests = make_http(lambda request: httpx2.Response(200, json=DISCOVERY))
    cache = await make_cache()
    openid = settings.openid
    assert openid is not None

    async with http:
        provider = await get_openid_provider(http=http, cache=cache, settings=settings)
        reused = await get_openid_provider(http=http, cache=cache, settings=settings)

    assert str(provider.discovery.issuer) == "https://idp.example/"
    assert provider.client_id.get_secret_value() == "test-client"
    assert reused == provider
    assert len(requests) == 1
    assert str(requests[0].url) == str(openid.discovery_url)


async def test_get_openid_provider_is_scoped_to_the_provider(
    settings: Settings,
    make_cache: MakeCache,
) -> None:
    http, requests = make_http(lambda request: httpx2.Response(200, json=DISCOVERY))
    cache = await make_cache()
    openid = settings.openid
    assert openid is not None

    async with http:
        await get_openid_provider(http=http, cache=cache, settings=settings)

        # Changing providers must not reuse another provider's metadata.
        other = settings.model_copy(
            update={
                "openid": openid.model_copy(
                    update={
                        "discovery_url": "https://other.example/.well-known/openid-configuration",
                    },
                ),
            },
        )
        await get_openid_provider(http=http, cache=cache, settings=other)

    assert len(requests) == 2


async def test_get_openid_provider_caches_failures(
    settings: Settings,
    make_cache: MakeCache,
) -> None:
    http, requests = make_http(lambda request: httpx2.Response(503))
    cache = await make_cache()

    async with http:
        with pytest.raises(HTTPException) as failed:
            await get_openid_provider(http=http, cache=cache, settings=settings)

        assert failed.value.status_code == 500
        assert failed.value.detail == "OpenID provider is unavailable"

        marker = await cache.get(discovery_key(settings))
        assert isinstance(marker, str)
        assert marker.startswith("ERROR: ")
        assert "HTTP 503" in marker

        # While the marker lives, the provider is not probed again.
        with pytest.raises(HTTPException):
            await get_openid_provider(http=http, cache=cache, settings=settings)

    assert len(requests) == 1


async def test_get_openid_provider_rejects_malformed_discovery(
    settings: Settings,
    make_cache: MakeCache,
) -> None:
    http, requests = make_http(lambda request: httpx2.Response(200, text="not json"))
    cache = await make_cache()

    async with http:
        with pytest.raises(HTTPException) as failed:
            await get_openid_provider(http=http, cache=cache, settings=settings)

    assert failed.value.status_code == 500
    assert failed.value.detail == "OpenID provider is unavailable"
    marker = await cache.get(discovery_key(settings))
    assert isinstance(marker, str)
    assert "malformed response" in marker
    assert len(requests) == 1


async def test_get_openid_provider_requires_configuration(make_cache: MakeCache) -> None:
    http, _ = make_http(lambda request: httpx2.Response(200, json=DISCOVERY))
    cache = await make_cache()

    async with http:
        with pytest.raises(HTTPException) as failed:
            await get_openid_provider(http=http, cache=cache, settings=Settings(_env_file=None))

    assert failed.value.status_code == 500
    assert failed.value.detail == "OpenID is not configured (.env)"


async def test_get_openid_provider_jwks_fetches_and_caches_keys(
    settings: Settings,
    make_cache: MakeCache,
) -> None:
    http, requests = make_http(lambda request: httpx2.Response(200, json=JWKS))
    cache = await make_cache()
    provider = make_provider(settings)

    async with http:
        keys = await get_openid_provider_jwks(
            cache=cache,
            http=http,
            provider=provider,
            settings=settings,
        )
        reused = await get_openid_provider_jwks(
            cache=cache,
            http=http,
            provider=provider,
            settings=settings,
        )

    assert [key.kid for key in keys.keys] == ["test-key"]
    assert [key.kid for key in reused.keys] == ["test-key"]
    assert len(requests) == 1
    assert str(requests[0].url) == str(provider.discovery.jwks_uri)


async def test_get_openid_provider_jwks_caches_failures(
    settings: Settings,
    make_cache: MakeCache,
) -> None:
    http, requests = make_http(lambda request: httpx2.Response(503))
    cache = await make_cache()
    provider = make_provider(settings)

    async with http:
        with pytest.raises(HTTPException) as failed:
            await get_openid_provider_jwks(
                cache=cache,
                http=http,
                provider=provider,
                settings=settings,
            )

        assert failed.value.status_code == 500
        assert failed.value.detail == "OpenID provider is unavailable"

        marker = await cache.get(jwks_key(settings))
        assert isinstance(marker, str)
        assert marker.startswith("ERROR: ")
        assert "HTTP 503" in marker

        # While the marker lives, the keys are not fetched again.
        with pytest.raises(HTTPException):
            await get_openid_provider_jwks(
                cache=cache,
                http=http,
                provider=provider,
                settings=settings,
            )

    assert len(requests) == 1


async def test_get_openid_provider_jwks_rejects_unsupported_keys(
    settings: Settings,
    make_cache: MakeCache,
) -> None:
    http, requests = make_http(
        lambda request: httpx2.Response(200, json={"keys": [{"kty": "unsupported"}]}),
    )
    cache = await make_cache()
    provider = make_provider(settings)

    async with http:
        with pytest.raises(HTTPException) as failed:
            await get_openid_provider_jwks(
                cache=cache,
                http=http,
                provider=provider,
                settings=settings,
            )

    assert failed.value.status_code == 500
    assert failed.value.detail == "OpenID provider is unavailable"
    marker = await cache.get(jwks_key(settings))
    assert isinstance(marker, str)
    assert "no supported JWKs found" in marker
    assert len(requests) == 1


async def test_get_openid_provider_jwks_rejects_malformed_jwks(
    settings: Settings,
    make_cache: MakeCache,
) -> None:
    http, requests = make_http(lambda request: httpx2.Response(200, text="not json"))
    cache = await make_cache()
    provider = make_provider(settings)

    async with http:
        with pytest.raises(HTTPException) as failed:
            await get_openid_provider_jwks(
                cache=cache,
                http=http,
                provider=provider,
                settings=settings,
            )

    assert failed.value.status_code == 500
    marker = await cache.get(jwks_key(settings))
    assert isinstance(marker, str)
    assert "malformed response" in marker
    assert len(requests) == 1


async def test_get_openid_provider_jwks_requires_configuration(make_cache: MakeCache) -> None:
    http, _ = make_http(lambda request: httpx2.Response(200, json=JWKS))
    cache = await make_cache()
    settings = Settings(_env_file=None)
    provider = OpenIDProvider(
        client_id="test-client",
        client_secret="test-secret",  # noqa: S106
        discovery=DISCOVERY,
    )

    async with http:
        with pytest.raises(HTTPException) as failed:
            await get_openid_provider_jwks(
                cache=cache,
                http=http,
                provider=provider,
                settings=settings,
            )

    assert failed.value.status_code == 500
    assert failed.value.detail == "OpenID is not configured (.env)"
