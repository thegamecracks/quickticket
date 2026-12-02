import logging
import time
from typing import Annotated, cast

from fastapi import Depends, HTTPException

from quickticket.dependencies.state import (
    HTTPClientDep,
    SettingsDep,
    StateDep,
)
from quickticket.search import SearchKeyError, fetch_search_key
from quickticket.settings import SearchSettings

__all__ = (
    "SEARCH_KEY_TTL",
    "SearchKeyDep",
    "SearchKeyTTLDep",
    "SearchSettingsDep",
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
