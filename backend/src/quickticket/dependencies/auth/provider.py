"""OpenID provider discovery and OAuth client dependencies."""

import logging
from datetime import timedelta
from typing import Annotated, NoReturn
from urllib.parse import quote

from fastapi import Depends, HTTPException
from joserfc.errors import MissingKeyError
from joserfc.jwk import KeySet
from pydantic_core import from_json

from quickticket.cache import (
    FetchFailed,
    cache_error_message,
    cache_key,
    cache_mark_failed,
    cached_fetch,
)
from quickticket.dependencies.cache import CacheDep, SettingsDep
from quickticket.dependencies.state import HTTPClientDep
from quickticket.oauth import OAuth2Client, OpenIDProvider

__all__ = (
    "OAuth2ClientDep",
    "OpenIDProviderDep",
    "OpenIDProviderJWKsDep",
    "get_oauth_client",
    "get_openid_provider",
    "get_openid_provider_jwks",
)

_CACHE_ERROR_TTL = timedelta(minutes=1)
_PROVIDER_TTL = timedelta(hours=1)
"""How long a provider's discovery document and signing keys are reused."""
log = logging.getLogger(__name__)


async def _get_discovery_cache_key(settings: SettingsDep) -> str:
    # Prevents reusing cached responses when changing between providers
    if settings.openid is None:
        _raise_missing_openid_settings()

    discovery_url = quote(str(settings.openid.discovery_url), "")
    return f"openid/{discovery_url}"


def _raise_missing_openid_settings() -> NoReturn:
    log.error(
        "OpenID is not configured; do you have the BACKEND__OPENID__* environment variables set?",
    )
    raise HTTPException(500, "OpenID is not configured (.env)")


async def get_openid_provider(
    http: HTTPClientDep,
    cache: CacheDep,
    settings: SettingsDep,
) -> OpenIDProvider:
    """Return the provider discovery document, caching successes and failures.

    Discovery is fetched once per provider and shared through the cache, so a
    provider that is unreachable or misconfigured is probed at most once per
    :data:`quickticket.cache.ERROR_TTL` instead of on every request.

    :param http: The client used to fetch the document.
    :param cache: The cache holding the document between fetches.
    :param settings: The settings identifying the provider.
    :returns: The provider, including its discovery document.
    :raises HTTPException: If OpenID is not configured or the provider is
        unavailable.
    """
    openid = settings.openid
    if openid is None:
        _raise_missing_openid_settings()

    async def fetch_discovery() -> str:
        log.info("Fetching discovery URL from OpenID provider")
        response = await http.get(str(openid.discovery_url))
        if not response.is_success:
            raise FetchFailed(
                f"OpenID discovery is misconfigured (HTTP {response.status_code})",
            )
        return response.text

    def parse_provider(data: str) -> OpenIDProvider:
        try:
            discovery = from_json(data)
            return OpenIDProvider(
                client_id=openid.client_id,
                client_secret=openid.client_secret,
                discovery=discovery,
            )
        except ValueError as exc:
            log.exception("Cannot parse provider")
            raise FetchFailed("OpenID discovery is misconfigured (malformed response)") from exc

    return await cached_fetch(
        cache,
        key=cache_key("openid", str(openid.discovery_url), "discovery"),
        ttl=_PROVIDER_TTL,
        fetch=fetch_discovery,
        parse=parse_provider,
        status=500,
        detail="OpenID provider is unavailable",
    )


async def get_openid_provider_jwks(
    cache: CacheDep,
    cache_key: _OpenIDCacheKeyDep,
    http: HTTPClientDep,
    provider: OpenIDProviderDep,
) -> KeySet:
    """Return the provider's signing keys, caching successes and failures.

    Keys are cached for an hour so token validation does not fetch JWKS on every
    request. A failure is cached briefly with the same error marker as provider
    discovery, allowing the provider to recover without a restart.
    """

    async def fail(message: str = "") -> NoReturn:
        message = f"OpenID JWKs are misconfigured ({message})"
        error = await cache_mark_failed(cache, jwks_key, message, expiry=_CACHE_ERROR_TTL)
        raise HTTPException(500, error)

    async def parse_key_set(data: str) -> KeySet:
        try:
            parsed = from_json(data)
        except ValueError:
            log.exception("Cannot parse JWKs")
            await fail("malformed response")

        try:
            return KeySet.import_key_set(parsed)
        except MissingKeyError:
            log.exception("No supported JWKs found")
            await fail("no supported JWKs found")

    jwks_key = f"{cache_key}/jwks"
    cached = await cache.get(jwks_key)
    if (error := cache_error_message(cached)) is not None:
        raise HTTPException(500, error)
    if cached is not None:
        return await parse_key_set(cached)

    log.info("Fetching JWKs from OpenID provider")
    response = await http.get(str(provider.discovery.jwks_uri))
    if not response.is_success:
        await fail(f"HTTP {response.status_code}")

    keys = await parse_key_set(response.text)
    await cache.set(jwks_key, response.text, expiry=timedelta(hours=1))
    return keys


async def get_oauth_client(provider: OpenIDProviderDep) -> OAuth2Client:
    return OAuth2Client(provider)


_OpenIDCacheKeyDep = Annotated[str, Depends(_get_discovery_cache_key)]
OAuth2ClientDep = Annotated[OAuth2Client, Depends(get_oauth_client)]
OpenIDProviderDep = Annotated[OpenIDProvider, Depends(get_openid_provider)]
OpenIDProviderJWKsDep = Annotated[KeySet, Depends(get_openid_provider_jwks)]
