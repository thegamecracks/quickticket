import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx2
from pydantic import BaseModel, ConfigDict, Field

from quickticket.models import Event, EventID
from quickticket.settings import SearchSettings

__all__ = (
    "DEFAULT_SEARCH_KEY_SPEC",
    "EVENTS_INDEX_SPEC",
    "EVENTS_INDEX_UID",
    "SEARCH_INDEX_SPECS",
    "SEARCH_KEY_ACTIONS",
    "SEARCH_KEY_DESCRIPTION",
    "SEARCH_KEY_INDEXES",
    "SEARCH_KEY_NAME",
    "SEARCH_KEY_UID",
    "SearchError",
    "SearchIndex",
    "SearchIndexError",
    "SearchIndexSpec",
    "SearchKey",
    "SearchKeyError",
    "SearchKeySpec",
    "build_event_document",
    "delete_event_document",
    "fetch_search_key",
    "index_event",
    "provision_search_indexes",
    "provision_search_key",
)

log = logging.getLogger(__name__)

SEARCH_KEY_UID = "00000000-0000-4000-8000-000000000000"
"""The UID identifying the search-only key managed by QuickTicket.

Meilisearch derives a key's value from its UID and the master key, so a fixed
UID keeps the value stable across restarts and lets every worker share it.

"""

SEARCH_KEY_NAME = "QuickTicket search key"
"""The name of the search-only key managed by QuickTicket."""

SEARCH_KEY_DESCRIPTION = "QuickTicket search-only key"
"""The description of the search-only key managed by QuickTicket."""

SEARCH_KEY_ACTIONS = ("search",)
"""The Meilisearch actions granted to the search-only key."""

EVENTS_INDEX_UID = "events"
"""The uid of the index holding event documents."""

SEARCH_KEY_INDEXES = (EVENTS_INDEX_UID, "venues", "organizations")
"""The indexes the search-only key may search."""


@dataclass(frozen=True, kw_only=True)
class SearchKeySpec:
    """The desired definition of the search-only API key."""

    uid: str = SEARCH_KEY_UID
    """The UID identifying the key."""
    name: str = SEARCH_KEY_NAME
    """The name shown in Meilisearch."""
    description: str = SEARCH_KEY_DESCRIPTION
    """The description shown in Meilisearch."""
    actions: tuple[str, ...] = SEARCH_KEY_ACTIONS
    """The actions the key may perform."""
    indexes: tuple[str, ...] = SEARCH_KEY_INDEXES
    """The indexes the key may access."""


DEFAULT_SEARCH_KEY_SPEC = SearchKeySpec()
"""The search-only key QuickTicket manages."""


@dataclass(frozen=True, kw_only=True)
class SearchIndexSpec:
    """The desired definition of a search index."""

    uid: str
    """The uid identifying the index."""
    primary_key: str = "id"
    """The document attribute used as the primary key."""
    settings: Mapping[str, Any] = field(default_factory=dict)
    """The index settings, as sent to ``PATCH /indexes/{uid}/settings``."""


EVENTS_INDEX_SPEC = SearchIndexSpec(
    uid=EVENTS_INDEX_UID,
    settings={
        "searchableAttributes": [
            "display_name",
            "description",
            "category",
            "venue.display_name",
            "venue.location_name",
            "organization.display_name",
        ],
        "filterableAttributes": [
            "category",
            "starts_at",
            "ends_at",
            "ticket_price.amount",
            "max_attendees",
            "venue.id",
            "venue.category",
            "organization.id",
            "_geo",
        ],
        "sortableAttributes": ["starts_at", "created_at", "ticket_price.amount"],
    },
)
"""The index holding event documents."""

SEARCH_INDEX_SPECS = (EVENTS_INDEX_SPEC,)
"""The indexes QuickTicket provisions."""


class SearchKey(BaseModel):
    """A Meilisearch API key.

    Validated from the responses of `GET /keys/{uid}`, `POST /keys`, and
    `PATCH /keys/{uid}`.

    """

    model_config = ConfigDict(populate_by_name=True)

    uid: str
    key: str
    name: str | None
    description: str | None
    actions: list[str]
    indexes: list[str]
    expires_at: datetime | None = Field(alias="expiresAt")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


class SearchIndex(BaseModel):
    """A Meilisearch index.

    Validated from the response of `GET /indexes/{uid}`.

    """

    model_config = ConfigDict(populate_by_name=True)

    uid: str
    primary_key: str = Field(alias="primaryKey")


class SearchError(RuntimeError):
    """Raised when Meilisearch cannot be reached or rejects a request."""


class SearchKeyError(SearchError):
    """Raised when the search-only API key cannot be provisioned or read."""


class SearchIndexError(SearchError):
    """Raised when a search index cannot be provisioned."""


class _RetryableSearchError(Exception):
    """Raised internally when provisioning should be retried."""


def _retry[T](
    action: str,
    call: Callable[[], T],
    *,
    error: type[SearchError],
    retry_timeout: float,
    retry_interval: float,
) -> T:
    """Call ``call`` until it succeeds or the retry deadline passes."""
    deadline = time.monotonic() + retry_timeout

    while True:
        try:
            return call()
        except _RetryableSearchError as exc:
            if time.monotonic() >= deadline:
                raise error(f"Timed out {action}: {exc}") from exc

            log.warning("Retrying %s: %s", action, exc)
            time.sleep(retry_interval)


def provision_search_key(
    client: httpx2.Client,
    *,
    spec: SearchKeySpec = DEFAULT_SEARCH_KEY_SPEC,
    retry_timeout: float = 30.0,
    retry_interval: float = 1.0,
) -> str:
    """Create or reconcile the search-only API key.

    Meilisearch generates a key's value from its UID and the master key, and it
    refuses to change a key's permissions after creation. This reuses the key
    with the given UID when its permissions already match, recreates it when
    they do not, and only updates its name and description in place.

    Returns:
        The UID of the search-only key.

    Raises:
        SearchKeyError: If the key cannot be provisioned.

    """
    return _retry(
        "provisioning the search-only API key",
        lambda: _provision_search_key_once(client, spec=spec),
        error=SearchKeyError,
        retry_timeout=retry_timeout,
        retry_interval=retry_interval,
    )


def _provision_search_key_once(
    client: httpx2.Client,
    *,
    spec: SearchKeySpec,
) -> str:
    response = _send(client, "GET", f"/keys/{spec.uid}")
    if response.status_code == 404:
        _create_key(client, spec=spec)
        return spec.uid

    _check_response(response, "get API key", error=SearchKeyError)
    key = _parse_key(response, expected_uid=spec.uid)

    if set(key.actions) != set(spec.actions) or set(key.indexes) != set(spec.indexes):
        log.info("Replacing search-only API key because its permissions changed")
        delete_response = _send(client, "DELETE", f"/keys/{spec.uid}")
        if delete_response.status_code != 404:
            _check_response(delete_response, "delete API key", error=SearchKeyError)

        _create_key(client, spec=spec)
        return spec.uid

    if key.name != spec.name or key.description != spec.description:
        patch_response = _send(
            client,
            "PATCH",
            f"/keys/{spec.uid}",
            json={"name": spec.name, "description": spec.description},
        )
        _check_response(patch_response, "update API key", error=SearchKeyError)
        _parse_key(patch_response, expected_uid=spec.uid)
        log.info("Updated search-only API key metadata (uid=%s)", spec.uid)

    log.info("Search-only API key is up to date (uid=%s)", spec.uid)
    return spec.uid


def provision_search_indexes(
    client: httpx2.Client,
    *,
    specs: Sequence[SearchIndexSpec] = SEARCH_INDEX_SPECS,
    retry_timeout: float = 30.0,
    retry_interval: float = 1.0,
) -> None:
    """Create each search index and apply its settings.

    Meilisearch reindexes every document in an index when its searchable,
    filterable, or sortable attributes change, so settings are applied here
    rather than by the tasks that sync individual documents.

    Raises:
        SearchIndexError: If an index cannot be provisioned.

    """
    for spec in specs:
        _retry(
            f"provisioning the {spec.uid} index",
            lambda spec=spec: _provision_search_index_once(client, spec=spec),
            error=SearchIndexError,
            retry_timeout=retry_timeout,
            retry_interval=retry_interval,
        )
        log.info("Search index %s is up to date", spec.uid)


def _provision_search_index_once(
    client: httpx2.Client,
    *,
    spec: SearchIndexSpec,
) -> None:
    response = _send(client, "GET", f"/indexes/{spec.uid}")
    if response.status_code == 404:
        create_response = _send(
            client,
            "POST",
            "/indexes",
            json={"uid": spec.uid, "primaryKey": spec.primary_key},
        )
        if create_response.status_code == 409:
            raise _RetryableSearchError(
                f"An index with uid {spec.uid} was created concurrently",
            )

        _check_response(create_response, "create index", error=SearchIndexError)
        log.info("Created search index %s", spec.uid)
    else:
        _check_response(response, "get index", error=SearchIndexError)
        index = _parse_index(response, expected_uid=spec.uid)
        if index.primary_key != spec.primary_key:
            raise SearchIndexError(
                f"Index {spec.uid!r} has primary key {index.primary_key!r}, "
                f"expected {spec.primary_key!r}. Delete the index to recreate it.",
            )

    settings_response = _send(
        client,
        "PATCH",
        f"/indexes/{spec.uid}/settings",
        json=dict(spec.settings),
    )
    _check_response(settings_response, "update index settings", error=SearchIndexError)


async def fetch_search_key(
    client: httpx2.AsyncClient,
    *,
    settings: SearchSettings,
    uid: str = SEARCH_KEY_UID,
) -> str:
    """Read the value of the search-only API key.

    Raises:
        SearchKeyError: If the key cannot be read.

    """
    try:
        response = await client.get(
            f"{_base_url(settings)}/keys/{uid}",
            headers=_master_key_headers(settings),
        )
    except httpx2.TransportError as exc:
        raise SearchKeyError(f"Meilisearch is unreachable: {exc}") from exc

    _check_response(
        response,
        "get API key",
        error=SearchKeyError,
        missing_message=(
            "The search-only API key does not exist. Run `quickticket search init-key`."
        ),
    )

    return _parse_key(response, expected_uid=uid).key


def _create_key(
    client: httpx2.Client,
    *,
    spec: SearchKeySpec,
) -> None:
    response = _send(
        client,
        "POST",
        "/keys",
        json={
            "uid": spec.uid,
            "name": spec.name,
            "description": spec.description,
            "actions": list(spec.actions),
            "indexes": list(spec.indexes),
            "expiresAt": None,
        },
    )

    if response.status_code == 409:
        raise _RetryableSearchError(
            f"An API key with uid {spec.uid} was created concurrently",
        )

    _check_response(response, "create API key", error=SearchKeyError)
    _parse_key(response, expected_uid=spec.uid)
    log.info("Provisioned search-only API key (uid=%s)", spec.uid)


def _parse_key(response: httpx2.Response, *, expected_uid: str) -> SearchKey:
    try:
        response.raise_for_status()
        key = SearchKey.model_validate_json(response.content)
    except (httpx2.HTTPStatusError, ValueError) as exc:
        raise SearchKeyError(f"Invalid API key response: {exc}") from exc

    if key.uid != expected_uid:
        raise SearchKeyError(
            f"Meilisearch returned API key {key.uid!r}, expected {expected_uid!r}",
        )

    return key


def _parse_index(response: httpx2.Response, *, expected_uid: str) -> SearchIndex:
    try:
        response.raise_for_status()
        index = SearchIndex.model_validate_json(response.content)
    except (httpx2.HTTPStatusError, ValueError) as exc:
        raise SearchIndexError(f"Invalid index response: {exc}") from exc

    if index.uid != expected_uid:
        raise SearchIndexError(
            f"Meilisearch returned index {index.uid!r}, expected {expected_uid!r}",
        )

    return index


def build_event_document(event: Event) -> dict[str, Any]:
    """Build the search document for an event.

    Venue and organization details are embedded so clients can filter and
    display results without joining against the API. A change to those rows
    therefore leaves this document stale until the event is next synced.

    """
    venue = event.venue
    location_coords = venue.location_coords
    document: dict[str, Any] = {
        "id": str(event.id),
        "created_at": _epoch_seconds(event.created_at),
        "display_name": event.display_name,
        "description": event.description,
        "category": event.category,
        "starts_at": _epoch_seconds(event.starts_at),
        "ends_at": _epoch_seconds(event.ends_at),
        "ticket_price": event.ticket_price.model_dump(mode="json"),
        "max_attendees": event.max_attendees,
        "venue": {
            "id": str(venue.id),
            "display_name": venue.display_name,
            "category": venue.category,
            "location_name": venue.location_name,
            "location_coords": location_coords.model_dump() if location_coords else None,
        },
        "organization": {
            "id": str(venue.organization.id),
            "display_name": venue.organization.display_name,
        },
    }
    if location_coords is not None:
        # Meilisearch only accepts coordinates in its reserved top-level field.
        document["_geo"] = location_coords.model_dump()
    return document


async def index_event(
    client: httpx2.AsyncClient,
    *,
    settings: SearchSettings,
    event: Event,
) -> None:
    """Add or replace an event's search document.

    Meilisearch replaces the whole document, so a document built from the
    event's current state is correct regardless of when the task runs.

    Raises:
        SearchError: If Meilisearch rejects the document.

    """
    response = await client.post(
        f"{_base_url(settings)}/indexes/{EVENTS_INDEX_UID}/documents",
        json=[build_event_document(event)],
        headers=_master_key_headers(settings),
    )
    _check_response(response, "index event", error=SearchError)


async def delete_event_document(
    client: httpx2.AsyncClient,
    *,
    settings: SearchSettings,
    event_id: EventID,
) -> None:
    """Remove an event's search document, if it has one.

    Raises:
        SearchError: If Meilisearch rejects the deletion.

    """
    response = await client.delete(
        f"{_base_url(settings)}/indexes/{EVENTS_INDEX_UID}/documents/{event_id}",
        headers=_master_key_headers(settings),
    )
    if response.status_code == 404:
        # The index or the document is already gone.
        return

    _check_response(response, "delete event document", error=SearchError)


def _epoch_seconds(value: datetime) -> int:
    """Convert a timestamp to the UNIX seconds Meilisearch sorts and filters."""
    return int(value.timestamp())


def _base_url(settings: SearchSettings) -> str:
    """Return the Meilisearch URL the backend connects to, without a slash."""
    return str(settings.url).rstrip("/")


def _master_key_headers(settings: SearchSettings) -> dict[str, str]:
    """Return the headers Meilisearch accepts for master-key requests."""
    return {"Authorization": f"Bearer {settings.master_api_key.get_secret_value()}"}


def _send(
    client: httpx2.Client,
    method: str,
    url: str,
    **kwargs: Any,
) -> httpx2.Response:
    try:
        response = client.request(method, url, **kwargs)
    except httpx2.TransportError as exc:
        raise _RetryableSearchError(str(exc)) from exc

    if response.status_code >= 500:
        raise _RetryableSearchError(
            f"Meilisearch returned {response.status_code}: {response.text}",
        )

    return response


def _check_response(
    response: httpx2.Response,
    action: str,
    *,
    error: type[SearchError],
    missing_message: str | None = None,
) -> None:
    if missing_message is not None and response.status_code == 404:
        raise error(missing_message)

    if response.status_code in (401, 403):
        raise error(
            "Meilisearch rejected the master API key. Check BACKEND__SEARCH__MASTER_API_KEY.",
        )

    if response.is_error:
        raise error(f"Failed to {action}: {response.status_code} {response.text}")
