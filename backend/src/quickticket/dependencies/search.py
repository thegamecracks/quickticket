"""Dependencies for search settings, the search-only key, and event indexing.

The search key is cached between webservers through
:func:`quickticket.cache.cached_fetch` to save requests to Meilisearch.

The request-scoped indexer records changed entities and dispatches their
sync tasks at the end of responses.

"""

import logging
from collections.abc import AsyncGenerator
from datetime import timedelta
from functools import partial
from typing import Annotated

from fastapi import Depends, HTTPException

from quickticket.cache import FetchFailed, cache_key, cached_fetch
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
    "SEARCH_KEY_TTL",
    "SearchIndexer",
    "SearchIndexerDep",
    "SearchKeyDep",
    "SearchSettingsDep",
    "get_search_indexer",
    "get_search_key",
    "get_search_settings",
)

log = logging.getLogger(__name__)

SEARCH_KEY_TTL = timedelta(minutes=1)
"""How long a fetched search-only key is reused."""


async def get_search_settings(settings: SettingsDep) -> SearchSettings:
    if settings.search is None:
        raise HTTPException(500, "Search is not configured (.env)")

    return settings.search


async def _fetch_search_key(search: SearchSettings) -> str:
    try:
        async with SearchRequest.open(search, retry=NO_RETRY) as request:
            return await SearchProvisioner(request=request).read_key()
    except SearchKeyError as exc:
        raise FetchFailed(f"Failed to fetch the search-only API key: {exc}") from exc


async def get_search_key(cache: CacheDep, search: SearchSettingsDep) -> str:
    """Return the search-only API key that clients authenticate with.

    The key is the same for every worker and request, so it is shared through
    the cache instead of being fetched by each process: Meilisearch derives the
    value from the master key, and a fetch costs a round trip.

    :param cache: The cache holding the key between fetches.
    :param search: The search settings identifying the Meilisearch instance.
    :returns: The search-only API key.
    :raises HTTPException: If the key cannot be fetched from Meilisearch.
    """
    return await cached_fetch(
        cache,
        # Scopes the key to the instance it was fetched from, so two deployments
        # sharing a cache cannot hand out each other's key.
        key=cache_key("search", str(search.url), "key"),
        ttl=SEARCH_KEY_TTL,
        fetch=partial(_fetch_search_key, search),
        parse=str,
        status=503,
        detail="Search is unavailable",
    )


SearchSettingsDep = Annotated[SearchSettings, Depends(get_search_settings)]
SearchKeyDep = Annotated[str, Depends(get_search_key)]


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
