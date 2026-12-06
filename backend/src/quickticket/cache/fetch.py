"""Cache-aside policy for values fetched from external resources.

Several resources are identical for every worker and request, so they are read
from the cache instead of being fetched each time: the search-only key, the
OpenID provider's discovery document, and its signing keys. Each one needs the
same five steps, so this module owns them once: read the cache, honour a
remembered failure, fetch, remember a failure, and store the value with a TTL.

A resource supplies only what is specific to it — a cache key, a fetch
callback, and a way to parse the cached text.

"""

import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from urllib.parse import quote

from fastapi import HTTPException

from .backends import Cache

__all__ = (
    "ERROR_TTL",
    "FetchFailed",
    "cache_key",
    "cached_fetch",
)

log = logging.getLogger(__name__)

ERROR_TTL = timedelta(minutes=1)
"""How long a failed fetch is remembered before the resource is retried."""

_ERROR_PREFIX = "ERROR: "


async def _mark_failed(
    cache: Cache,
    key: str,
    message: str,
    *,
    expiry: timedelta,
) -> str:
    """Store an error marker so later lookups fail without retrying.

    :param cache: The cache to store the marker in.
    :param key: The key whose lookup failed.
    :param message: Why the lookup failed, without any prefix.
    :param expiry: How long the marker lives before the lookup may retry.
    :returns: The formatted marker.
    """
    message = f"{_ERROR_PREFIX}{message} (can retry in: {expiry})".rstrip()
    log.warning("Storing error in cache [%s]: %s", key, message)
    await cache.set(key, message, expiry=expiry)
    return message


def _error_message(value: object) -> str | None:
    """Return the error marker stored in a cached value, if it holds one.

    :param value: The value returned by :meth:`Cache.get`.
    :returns: The stored marker, or ``None`` if the value is not one.
    """
    if isinstance(value, str) and value.startswith(_ERROR_PREFIX):
        return value
    return None


class FetchFailed(Exception):
    """Raised by a fetch or parse callback to remember why it failed.

    The message is stored as the failure marker. Any other exception is a bug
    in the callback and escapes, because a bug must not be remembered as "the
    resource is down" for the length of the marker's life.
    """


def cache_key(prefix: str, *parts: str) -> str:
    """Build a cache key from a resource prefix and its identifying parts.

    Each part is percent-encoded, so a URL can be used as a key component
    without colliding with the separator.

    :param prefix: The resource namespace, for example ``search``.
    :param parts: The values identifying the resource, for example its URL.
    :returns: The parts joined with ``/``.
    """
    return "/".join((prefix, *(quote(part, safe="") for part in parts)))


async def cached_fetch[T](
    cache: Cache,
    *,
    key: str,
    ttl: timedelta,
    fetch: Callable[[], Awaitable[str]],
    parse: Callable[[str], T],
    status: int,
    detail: str,
    error_ttl: timedelta = ERROR_TTL,
) -> T:
    """Return a resource's value, fetching it once and remembering failures.

    The cache stores the fetched text, not the parsed value, so a resource whose
    representation is not the caller's type can still be cached and parsed on
    every hit. A failed fetch or parse is stored as an error marker, so a down
    or misconfigured resource is probed once per :data:`ERROR_TTL` rather than
    on every request, and recovers when the marker expires.

    The failure marker is logged but never returned to the client: the caller
    decides what a client is told.

    :param cache: The cache holding the value between fetches.
    :param key: The cache key the value and marker are stored under.
    :param ttl: How long a fetched value is reused before it is fetched again.
    :param fetch: Fetches the resource's text, raising :class:`FetchFailed`.
    :param parse: Converts the text into the value the caller needs.
    :param status: The HTTP status returned when the resource is unavailable.
    :param detail: The HTTP detail returned when the resource is unavailable.
    :param error_ttl: How long a failure is remembered before retrying.
    :returns: The parsed value, from the cache or a fresh fetch.
    :raises HTTPException: If the resource is unavailable.
    """
    cached = await cache.get(key)
    if (error := _error_message(cached)) is not None:
        log.warning("Cached fetch failed [%s]: %s", key, error)
        raise HTTPException(status, detail)

    try:
        if cached is not None:
            assert isinstance(cached, str)
            return parse(cached)

        text = await fetch()
        value = parse(text)
    except FetchFailed as exc:
        await _mark_failed(cache, key, str(exc), expiry=error_ttl)
        raise HTTPException(status, detail) from exc

    await cache.set(key, text, expiry=ttl)
    return value
