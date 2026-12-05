"""Builders shared by the search tests.

The seam is built over :class:`~tests.search.fakes.FakeSearchBackend`, which
stands in for the Meilisearch SDK, and the responses the SDK's HTTP adapter
parses are built as dicts for the adapter's own tests.

"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from quickticket.search import (
    EVENTS_INDEX_UID,
    NO_RETRY,
    SEARCH_KEY_DESCRIPTION,
    SEARCH_KEY_NAME,
    SEARCH_KEY_UID,
    EventIndex,
    RetryPolicy,
    SearchProvisioner,
    SearchRequest,
)
from quickticket.search._backends import SearchBackend
from quickticket.settings import SearchSettings

SEARCH_SETTINGS = SearchSettings(
    url="http://search:7700/",
    public_url="http://127.0.0.1:7700",
    master_api_key="SearchMasterAPIKey",
)
"""The settings every search backend in the search tests connects with."""

RETRY = RetryPolicy(deadline=1, interval=0)
"""A retrying policy that does not sleep, for tests that count attempts."""


@asynccontextmanager
async def make_request(
    backend: SearchBackend,
    *,
    retry: RetryPolicy = NO_RETRY,
) -> AsyncGenerator[SearchRequest]:
    """Yield a seam over the given backend."""
    yield SearchRequest(backend=backend, retry=retry)


@asynccontextmanager
async def make_provisioner(
    backend: SearchBackend,
    *,
    retry: RetryPolicy = NO_RETRY,
) -> AsyncGenerator[SearchProvisioner]:
    """Yield a provisioner over the given backend."""
    async with make_request(backend, retry=retry) as request:
        yield SearchProvisioner(request=request)


@asynccontextmanager
async def make_index(
    backend: SearchBackend,
    *,
    retry: RetryPolicy = NO_RETRY,
) -> AsyncGenerator[EventIndex]:
    """Yield an events index over the given backend."""
    async with make_request(backend, retry=retry) as request:
        yield EventIndex(request=request)


def existing_key(**overrides: object) -> dict[str, object]:
    """Build the response Meilisearch gives for the search-only key."""
    key: dict[str, object] = {
        "uid": SEARCH_KEY_UID,
        "key": "search-key",
        "name": SEARCH_KEY_NAME,
        "description": SEARCH_KEY_DESCRIPTION,
        "actions": ["search"],
        "indexes": ["events", "venues", "organizations"],
        "expiresAt": None,
        "createdAt": "2024-01-01T00:00:00Z",
        "updatedAt": "2024-01-01T00:00:00Z",
    }
    key.update(overrides)
    return key


def index_response(**overrides: object) -> dict[str, object]:
    """Build the response Meilisearch gives for an index."""
    index: dict[str, object] = {
        "uid": EVENTS_INDEX_UID,
        "primaryKey": "id",
        "createdAt": "2024-01-01T00:00:00Z",
        "updatedAt": "2024-01-01T00:00:00Z",
    }
    index.update(overrides)
    return index


def task_response(uid: int, task_type: str) -> dict[str, object]:
    """Build a response the SDK parses as both a TaskInfo and a TaskResult."""
    return {
        "taskUid": uid,
        "uid": uid,
        "indexUid": EVENTS_INDEX_UID,
        "status": "succeeded",
        "type": task_type,
        "enqueuedAt": "2024-01-01T00:00:00Z",
    }
