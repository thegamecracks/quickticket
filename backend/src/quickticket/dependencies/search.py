"""Dependencies for search settings, the search-only key, and event indexing.

The search key is cached between webservers to save requests to Meilisearch.

The request-scoped indexer records changed entities and dispatches their
sync tasks at the end of responses.

"""

import logging
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import Annotated
from urllib.parse import quote

from fastapi import Depends, HTTPException

from quickticket.cache import cache_error_message, cache_mark_failed
from quickticket.dependencies.cache import CacheDep
from quickticket.dependencies.state import SettingsDep
from quickticket.models import Event, EventID
from quickticket.search import (
    NO_RETRY,
    SearchKeyError,
    SearchProvisioner,
    SearchRequest,
)
from quickticket.settings import SearchSettings
from quickticket.tasks.search import sync_event

__all__ = (
    "SEARCH_KEY_ERROR_TTL",
    "SEARCH_KEY_TTL",
    "SearchIndexer",
    "SearchIndexerDep",
    "SearchKeyDep",
    "SearchKeyTTLDep",
    "SearchSettingsDep",
    "get_search_indexer",
    "get_search_key",
    "get_search_key_ttl",
    "get_search_settings",
)

log = logging.getLogger(__name__)

SEARCH_KEY_TTL = timedelta(minutes=1)
"""How long a fetched search-only key is reused."""

SEARCH_KEY_ERROR_TTL = timedelta(minutes=1)
"""How long a failed key fetch is remembered before retrying."""


async def get_search_settings(settings: SettingsDep) -> SearchSettings:
    if settings.search is None:
        raise HTTPException(500, "Search is not configured (.env)")

    return settings.search


async def get_search_key_ttl() -> timedelta:
    """Return how long a fetched search-only key is reused."""
    return SEARCH_KEY_TTL


async def _get_search_cache_key(search: SearchSettingsDep) -> str:
    # Scopes the cached key to the instance it was fetched from, so two
    # deployments sharing a cache cannot hand out each other's key.
    return f"search/{quote(str(search.url), '')}/key"


async def get_search_key(
    cache: CacheDep,
    cache_key: _SearchCacheKeyDep,
    search: SearchSettingsDep,
    ttl: SearchKeyTTLDep,
) -> str:
    """Return the search-only API key that clients authenticate with.

    The key is the same for every worker and request, so it is shared through
    the cache instead of being fetched by each process: Meilisearch derives the
    value from the master key, and a fetch costs a round trip. A failed fetch
    is cached too, so a down instance is probed once per
    :data:`SEARCH_KEY_ERROR_TTL` rather than on every request.

    :param cache: The cache holding the key between fetches.
    :param cache_key: The key the cached value is stored under.
    :param search: The search settings identifying the Meilisearch instance.
    :param ttl: How long a fetched key is reused before it is fetched again.
    :returns: The search-only API key.
    :raises HTTPException: If the key cannot be fetched from Meilisearch.
    """
    cached = await cache.get(cache_key)
    if (error := cache_error_message(cached)) is not None:
        log.warning("Search is unavailable: %s", error)
        raise HTTPException(503, "Search is unavailable")
    if isinstance(cached, str):
        return cached

    try:
        async with SearchRequest.open(search, retry=NO_RETRY) as request:
            key = await SearchProvisioner(request=request).read_key()
    except SearchKeyError as exc:
        await cache_mark_failed(
            cache,
            cache_key,
            f"Failed to fetch the search-only API key: {exc}",
            expiry=SEARCH_KEY_ERROR_TTL,
        )
        raise HTTPException(503, "Search is unavailable") from exc

    await cache.set(cache_key, key, expiry=ttl)
    return key


SearchSettingsDep = Annotated[SearchSettings, Depends(get_search_settings)]
SearchKeyTTLDep = Annotated[timedelta, Depends(get_search_key_ttl)]
SearchKeyDep = Annotated[str, Depends(get_search_key)]
_SearchCacheKeyDep = Annotated[str, Depends(_get_search_cache_key)]


class SearchIndexer:
    """Collects the entities whose search documents a request changed.

    Only IDs are recorded: the dispatched task re-reads each entity, so a
    request never has to hand its state to the task queue. Recording an entity
    twice collapses into one dispatch.

    """

    def __init__(self) -> None:
        # Keyed by ID so that a request changing one entity twice dispatches once.
        self._events: dict[EventID, None] = {}

    def reindex_event(self, event: Event) -> None:
        """Queue an event to be re-indexed when the request finishes."""
        self._events[event.id] = None

    async def flush(self) -> None:
        """Dispatch a sync task for every queued entity."""
        pending = self._events
        self._events = {}

        for event_id in pending:
            try:
                await sync_event(event_id).dispatch()
            except Exception:
                # Search is best-effort: the database is the source of truth.
                log.exception("Failed to dispatch an event sync (event_id=%s)", event_id)


async def get_search_indexer(settings: SettingsDep) -> AsyncGenerator[SearchIndexer]:
    indexer = SearchIndexer()
    try:
        yield indexer
    finally:
        # Request-scoped, so this runs after the response is sent, by which
        # point the function-scoped session has committed. A request that rolls
        # back may still dispatch its entities; since the task re-reads the
        # database, re-syncing them is harmless.
        if settings.search is not None:
            await indexer.flush()


SearchIndexerDep = Annotated[SearchIndexer, Depends(get_search_indexer, scope="request")]
