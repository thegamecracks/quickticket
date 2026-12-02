import logging
import time
from collections.abc import AsyncGenerator
from typing import Annotated, cast

from fastapi import Depends, HTTPException

from quickticket.dependencies.state import (
    HTTPClientDep,
    SettingsDep,
    StateDep,
)
from quickticket.models import Event, EventID
from quickticket.search import SearchKeyError, fetch_search_key
from quickticket.settings import SearchSettings
from quickticket.tasks.search import sync_event

__all__ = (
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

SEARCH_KEY_TTL = 60.0
"""How long a fetched search-only key is reused, in seconds."""


async def get_search_settings(settings: SettingsDep) -> SearchSettings:
    if settings.search is None:
        raise HTTPException(500, "Search is not configured (.env)")

    return settings.search


async def get_search_key_ttl() -> float:
    """Return how long a fetched search-only key is reused."""
    return SEARCH_KEY_TTL


async def get_search_key(
    search: SearchSettingsDep,
    state: StateDep,
    client: HTTPClientDep,
    ttl: SearchKeyTTLDep,
) -> str:
    cached = cast("tuple[float, str] | None", getattr(state, "search_key", None))
    now = time.monotonic()
    if cached is not None and now - cached[0] < ttl:
        return cached[1]

    try:
        key = await fetch_search_key(
            client,
            url=str(search.url),
            master_api_key=search.master_api_key.get_secret_value(),
        )
    except SearchKeyError as exc:
        log.warning("Failed to fetch the search-only API key: %s", exc)
        raise HTTPException(503, "Search is unavailable") from exc

    state.search_key = (now, key)
    return key


SearchSettingsDep = Annotated[SearchSettings, Depends(get_search_settings)]
SearchKeyTTLDep = Annotated[float, Depends(get_search_key_ttl)]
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
