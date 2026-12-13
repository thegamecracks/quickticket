"""Dependencies for search settings, the search-only key, and event indexing.

The search key is cached between webservers through
:func:`quickticket.cache.cached_fetch` to save requests to Meilisearch.

The request-scoped indexer records changed entities and queues their sync tasks
on the request's task dispatcher.

"""

from datetime import timedelta
from functools import partial
from typing import Annotated

from fastapi import Depends, HTTPException

from quickticket.cache import FetchFailed, cache_key, cached_fetch
from quickticket.dependencies.cache import CacheDep
from quickticket.dependencies.state import SettingsDep
from quickticket.dependencies.tasks import TaskDispatcher, TaskDispatcherDep
from quickticket.models import Event, EventID
from quickticket.search import (
    NO_RETRY,
    SEARCH_KEY_UID,
    SearchClient,
    SearchKeyError,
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

SEARCH_KEY_TTL = timedelta(minutes=1)
"""How long a fetched search-only key is reused."""


async def get_search_settings(settings: SettingsDep) -> SearchSettings:
    if settings.search is None:
        raise HTTPException(501, "Search is not configured (.env)")

    return settings.search


async def _fetch_search_key(search: SearchSettings) -> str:
    try:
        async with SearchClient.open(search, retry=NO_RETRY) as client:
            return await client.read_key(SEARCH_KEY_UID)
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
    twice collapses into one task, and the tasks are queued as ``always``
    because a sync of a rolled-back write converges on the next read.

    """

    def __init__(self, dispatcher: TaskDispatcher | None = None) -> None:
        # An indexer without a dispatcher queues nothing, which is how an
        # unconfigured search turns indexing off for a request.
        self._dispatcher = dispatcher
        # Keyed by ID so that a request changing one entity twice dispatches once.
        self._events: dict[EventID, None] = {}

    def reindex_event(self, event: Event) -> None:
        """Queue an event to be re-indexed when the request finishes."""
        if self._dispatcher is None or event.id in self._events:
            return

        self._events[event.id] = None
        self._dispatcher.always(sync_event(event.id))


async def get_search_indexer(
    settings: SettingsDep,
    dispatcher: TaskDispatcherDep,
) -> SearchIndexer:
    """Return the indexer for one request, or one that queues nothing.

    Search is optional, so an unconfigured deployment records no entities:
    there is no index to sync them to, and the task the worker would run
    returns without doing anything.
    """
    if settings.search is None:
        return SearchIndexer()

    return SearchIndexer(dispatcher)


SearchIndexerDep = Annotated[SearchIndexer, Depends(get_search_indexer)]
