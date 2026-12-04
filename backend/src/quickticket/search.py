"""Meilisearch access, provisioning specs, and event search documents.

All Meilisearch access goes through :class:`SearchClient`, which owns the SDK
client and translates its errors.

The specs defined here describe the key and indexes the CLI provisions,
:func:`build_event_document` builds the documents the sync task writes, and
:func:`reindex_events` rebuilds the events index from the database.

"""

import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

import anyio
from meilisearch_python_sdk import AsyncClient
from meilisearch_python_sdk.errors import (
    MeilisearchApiError,
    MeilisearchCommunicationError,
    MeilisearchTimeoutError,
)
from meilisearch_python_sdk.models.client import KeyCreate, KeyUpdate
from meilisearch_python_sdk.models.documents import DocumentsInfo
from meilisearch_python_sdk.models.settings import MeilisearchSettings
from meilisearch_python_sdk.models.task import TaskInfo, TaskResult
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from quickticket.models import Event, EventID, Venue
from quickticket.settings import SearchSettings

__all__ = (
    "CLIENT_TIMEOUT",
    "DEFAULT_SEARCH_KEY_SPEC",
    "EVENTS_INDEX_SPEC",
    "EVENTS_INDEX_UID",
    "INDEX_TASK_TIMEOUT_MS",
    "PROVISION_TASK_TIMEOUT_MS",
    "REINDEX_BATCH_SIZE",
    "SEARCH_INDEX_SPECS",
    "SEARCH_KEY_ACTIONS",
    "SEARCH_KEY_DESCRIPTION",
    "SEARCH_KEY_INDEXES",
    "SEARCH_KEY_NAME",
    "SEARCH_KEY_UID",
    "SearchClient",
    "SearchError",
    "SearchIndexError",
    "SearchIndexSpec",
    "SearchKeyError",
    "SearchKeySpec",
    "build_event_document",
    "reindex_events",
)

log = logging.getLogger(__name__)

CLIENT_TIMEOUT = 5
"""The request timeout, in seconds, for the client that ``SearchClient`` owns."""

PROVISION_TASK_TIMEOUT_MS = 30_000
"""How long to wait for a provisioning task to finish, in milliseconds."""

INDEX_TASK_TIMEOUT_MS = 60_000
"""How long to wait for a document indexing task to finish, in milliseconds."""

REINDEX_BATCH_SIZE = 1000
"""How many events to read from the database and send per indexing batch."""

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


class _KeyCreate(KeyCreate):
    """A key creation request that also carries the key's UID.

    The SDK's ``KeyCreate`` omits ``uid``, which Meilisearch otherwise
    generates. QuickTicket has to choose it, because the key's value is derived
    from it.

    """

    uid: str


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

    def to_create(self) -> KeyCreate:
        """Build the request that creates this key."""
        return _KeyCreate(
            uid=self.uid,
            name=self.name,
            description=self.description,
            actions=list(self.actions),
            indexes=list(self.indexes),
            expires_at=None,
        )


DEFAULT_SEARCH_KEY_SPEC = SearchKeySpec()
"""The search-only key QuickTicket manages."""


@dataclass(frozen=True, kw_only=True)
class SearchIndexSpec:
    """The desired definition of a search index."""

    uid: str
    """The uid identifying the index."""
    primary_key: str = "id"
    """The document attribute used as the primary key."""
    settings: MeilisearchSettings
    """The index settings, applied after the index is created."""


EVENTS_INDEX_SPEC = SearchIndexSpec(
    uid=EVENTS_INDEX_UID,
    settings=MeilisearchSettings(
        searchable_attributes=[
            "display_name",
            "description",
            "category",
            "venue.display_name",
            "venue.location_name",
            "organization.display_name",
        ],
        filterable_attributes=[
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
        sortable_attributes=["starts_at", "created_at", "ticket_price.amount"],
    ),
)
"""The index holding event documents."""

SEARCH_INDEX_SPECS = (EVENTS_INDEX_SPEC,)
"""The indexes QuickTicket provisions."""


class SearchError(RuntimeError):
    """Raised when Meilisearch cannot be reached or rejects a request."""


class SearchKeyError(SearchError):
    """Raised when the search-only API key cannot be provisioned or read."""


class SearchIndexError(SearchError):
    """Raised when a search index cannot be provisioned."""


class _RetryableSearchError(Exception):
    """Raised internally when provisioning should be retried."""


class SearchClient:
    """An authenticated connection to Meilisearch.

    Wraps the SDK's client, which attaches the master key itself, so callers
    never handle the secret, and translates the SDK's errors into QuickTicket's.

    Every instance owns an HTTP client, so it must be closed: use
    `from_settings()` wherever one is built and discarded.

    """

    def __init__(self, settings: SearchSettings) -> None:
        self.settings = settings
        self._client = AsyncClient(
            str(settings.url),
            settings.master_api_key.get_secret_value(),
            timeout=CLIENT_TIMEOUT,
        )

    @classmethod
    @asynccontextmanager
    async def from_settings(
        cls,
        settings: SearchSettings,
    ) -> AsyncGenerator[SearchClient]:
        """Open a client for the configured Meilisearch instance."""
        client = cls(settings)
        try:
            yield client
        finally:
            await client.aclose()

    async def aclose(self) -> None:
        """Close the HTTP client this instance owns."""
        await self._client.aclose()

    async def fetch_key(self, uid: str = SEARCH_KEY_UID) -> str:
        """Read the value of the search-only API key.

        :raises SearchKeyError: If the key cannot be read.

        """
        key = await self._call(
            "get API key",
            self._client.get_key(uid),
            error=SearchKeyError,
            retryable=False,
            missing_ok=True,
        )
        if key is None:
            raise SearchKeyError(
                "The search-only API key does not exist. Run `quickticket search init-key`.",
            )

        return key.key

    async def provision_key(
        self,
        *,
        spec: SearchKeySpec = DEFAULT_SEARCH_KEY_SPEC,
        retry_timeout: float = 30.0,
        retry_interval: float = 1.0,
    ) -> None:
        """Create or reconcile the search-only API key.

        Meilisearch generates a key's value from its UID and the master key,
        and it refuses to change a key's permissions after creation. This
        reuses the key with the given UID when its permissions already match,
        recreates it when they do not, and only updates its name and
        description in place.

        :raises SearchKeyError: If the key cannot be provisioned.

        """
        await _retry(
            "provisioning the search-only API key",
            lambda: self._provision_key_once(spec=spec),
            error=SearchKeyError,
            retry_timeout=retry_timeout,
            retry_interval=retry_interval,
        )

    async def provision_indexes(
        self,
        *,
        specs: Sequence[SearchIndexSpec] = SEARCH_INDEX_SPECS,
        retry_timeout: float = 30.0,
        retry_interval: float = 1.0,
    ) -> None:
        """Create each search index and apply its settings.

        Meilisearch reindexes every document in an index when its searchable,
        filterable, or sortable attributes change, so settings are applied here
        rather than by the tasks that sync individual documents.

        :raises SearchIndexError: If an index cannot be provisioned.

        """
        for spec in specs:
            await _retry(
                f"provisioning the {spec.uid} index",
                lambda spec=spec: self._provision_index_once(spec=spec),
                error=SearchIndexError,
                retry_timeout=retry_timeout,
                retry_interval=retry_interval,
            )
            log.info("Search index %s is up to date", spec.uid)

    async def index_event(self, event: Event) -> None:
        """Add or replace an event's search document.

        Meilisearch replaces the whole document, so a document built from the
        event's current state is correct regardless of when the task runs.

        :raises SearchError: If Meilisearch rejects the document.

        """
        await self._call(
            "index event",
            self._client.index(EVENTS_INDEX_UID).add_documents(
                [build_event_document(event)],
            ),
            error=SearchError,
        )

    async def require_event_index(self) -> None:
        """Ensure the events index exists before documents are written.

        Meilisearch creates an index from the first document it receives, which
        would leave the index without the settings ``search init-indexes``
        applies. Refusing here keeps provisioning in one command.

        :raises SearchError: If the index is missing or Meilisearch rejects the request.
        """
        index = await self._call(
            "get index",
            self._client.get_raw_index(EVENTS_INDEX_UID),
            error=SearchError,
        )
        if index is None:
            raise SearchError(
                f"The {EVENTS_INDEX_UID!r} index does not exist. "
                "Run `quickticket search init-indexes` first.",
            )

    async def add_event_documents(self, documents: Sequence[dict[str, Any]]) -> None:
        """Add or replace a batch of event search documents.

        :param documents: The documents built by :func:`build_event_document`.
        :raises SearchError: If Meilisearch rejects the documents or their task fails.
        """
        task = cast(
            TaskInfo,
            await self._call(
                "index event documents",
                self._client.index(EVENTS_INDEX_UID).add_documents(list(documents)),
                error=SearchError,
            ),
        )
        await self._wait_for_task(task.task_uid, action="index event documents")

    async def delete_event_document(self, event_id: EventID) -> None:
        """Remove an event's search document, if it has one.

        :raises SearchError: If Meilisearch rejects the deletion.

        """
        await self._call(
            "delete event document",
            self._client.index(EVENTS_INDEX_UID).delete_document(str(event_id)),
            error=SearchError,
            missing_ok=True,
        )

    async def delete_event_documents(self, event_ids: Sequence[str]) -> None:
        """Remove a batch of event search documents.

        :param event_ids: The IDs of the documents to remove.
        :raises SearchError: If Meilisearch rejects the deletion or its task fails.
        """
        task = cast(
            TaskInfo,
            await self._call(
                "delete event documents",
                self._client.index(EVENTS_INDEX_UID).delete_documents(list(event_ids)),
                error=SearchError,
            ),
        )
        await self._wait_for_task(task.task_uid, action="delete event documents")

    async def prune_event_documents(self, keep_ids: Collection[str]) -> int:
        """Delete the documents whose events are no longer in the database.

        The whole index is read before anything is deleted, because each
        deletion would otherwise shift the offsets of the pages still to read.

        :param keep_ids: The IDs of the documents that still have an event.
        :returns: The number of documents deleted.
        :raises SearchError: If Meilisearch rejects a request or a task fails.
        """
        index = self._client.index(EVENTS_INDEX_UID)
        stale_ids: list[str] = []
        offset = 0
        while True:
            page = cast(
                DocumentsInfo,
                await self._call(
                    "list event documents",
                    index.get_documents(
                        fields=["id"],
                        offset=offset,
                        limit=REINDEX_BATCH_SIZE,
                    ),
                    error=SearchError,
                ),
            )
            stale_ids.extend(
                str(document["id"])
                for document in page.results
                if str(document["id"]) not in keep_ids
            )
            offset += len(page.results)
            if not page.results or offset >= page.total:
                break

        for start in range(0, len(stale_ids), REINDEX_BATCH_SIZE):
            await self.delete_event_documents(stale_ids[start : start + REINDEX_BATCH_SIZE])

        return len(stale_ids)

    async def _provision_key_once(self, *, spec: SearchKeySpec) -> None:
        key = await self._call(
            "get API key",
            self._client.get_key(spec.uid),
            error=SearchKeyError,
            missing_ok=True,
        )
        if key is None:
            await self._call(
                "create API key",
                self._client.create_key(spec.to_create()),
                error=SearchKeyError,
            )
            log.info("Provisioned search-only API key (uid=%s)", spec.uid)
            return

        same_actions = set(key.actions) == set(spec.actions)
        same_indexes = set(key.indexes) == set(spec.indexes)
        if not (same_actions and same_indexes):
            log.info("Replacing search-only API key because its permissions changed")
            await self._call(
                "delete API key",
                self._client.delete_key(spec.uid),
                error=SearchKeyError,
                missing_ok=True,
            )
            await self._call(
                "create API key",
                self._client.create_key(spec.to_create()),
                error=SearchKeyError,
            )
            return

        if key.name != spec.name or key.description != spec.description:
            await self._call(
                "update API key",
                self._client.update_key(
                    KeyUpdate(key=spec.uid, name=spec.name, description=spec.description),
                ),
                error=SearchKeyError,
            )
            log.info("Updated search-only API key metadata (uid=%s)", spec.uid)

        log.info("Search-only API key is up to date (uid=%s)", spec.uid)

    async def _provision_index_once(self, *, spec: SearchIndexSpec) -> None:
        info = await self._call(
            "get index",
            self._client.get_raw_index(spec.uid),
            error=SearchIndexError,
        )
        if info is None:
            await self._call(
                "create index",
                self._client.create_index(
                    spec.uid,
                    spec.primary_key,
                    settings=spec.settings,
                    wait=True,
                    timeout_in_ms=PROVISION_TASK_TIMEOUT_MS,
                ),
                error=SearchIndexError,
            )
            log.info("Created search index %s", spec.uid)
            return

        if info.uid != spec.uid:
            raise SearchIndexError(
                f"Meilisearch returned index {info.uid!r}, expected {spec.uid!r}",
            )

        if info.primary_key != spec.primary_key:
            raise SearchIndexError(
                f"Index {spec.uid!r} has primary key {info.primary_key!r}, "
                f"expected {spec.primary_key!r}. Delete the index to recreate it.",
            )

        await self._call(
            "update index settings",
            self._client.index(spec.uid).update_settings(spec.settings),
            error=SearchIndexError,
        )

    async def _wait_for_task(self, task_uid: int, *, action: str) -> None:
        """Wait for a task, reporting a failed or canceled task as an error."""
        result = cast(
            TaskResult,
            await self._call(
                action,
                self._client.wait_for_task(
                    task_uid,
                    timeout_in_ms=INDEX_TASK_TIMEOUT_MS,
                ),
                error=SearchError,
                retryable=False,
            ),
        )
        if result.status == "failed":
            detail = (result.error or {}).get("message", "unknown error")
            raise SearchError(f"Failed to {action}: {detail}")
        if result.status == "canceled":
            raise SearchError(f"Failed to {action}: the task was canceled")

    async def _call[T](
        self,
        action: str,
        call: Awaitable[T],
        *,
        error: type[SearchError],
        retryable: bool = True,
        missing_ok: bool = False,
    ) -> T | None:
        """Await a request, translating the SDK's errors into QuickTicket's.

        :returns:
            The request's result, or ``None`` when ``missing_ok`` is set and
            Meilisearch reports that the entity does not exist.

        """
        try:
            return await call
        except MeilisearchApiError as exc:
            if exc.status_code == 404 and missing_ok:
                return None

            raise _translate(exc, action, error=error, retryable=retryable) from exc
        except (MeilisearchCommunicationError, MeilisearchTimeoutError) as exc:
            if retryable:
                raise _RetryableSearchError(str(exc)) from exc

            raise error(f"Failed to {action}: {exc}") from exc
        except ValidationError as exc:
            raise error(f"Invalid response from Meilisearch: {exc}") from exc


async def reindex_events(session: AsyncSession, client: SearchClient) -> None:
    """Rebuild the events index from every event in the database.

    Documents are written before stale ones are pruned, so the index stays
    searchable throughout and a failed run leaves a superset of the correct
    documents rather than an empty index. The remaining race is a sync task
    that read a since-deleted event landing after the prune.

    :param session: The session used to read the events.
    :param client: The client used to write the documents.
    :raises SearchError: If Meilisearch rejects a document or a task fails.
    """
    indexed_ids: set[str] = set()
    last_id: EventID | None = None
    await client.require_event_index()
    while True:
        statement = (
            select(Event)
            .options(selectinload(Event.venue).selectinload(Venue.organization))
            .order_by(Event.id)
            .limit(REINDEX_BATCH_SIZE)
        )
        if last_id is not None:
            statement = statement.where(Event.id > last_id)

        events = (await session.scalars(statement)).all()
        if not events:
            break

        await client.add_event_documents([build_event_document(event) for event in events])
        indexed_ids.update(str(event.id) for event in events)
        last_id = events[-1].id
        log.info("Indexed %d events (%d total)", len(events), len(indexed_ids))

    removed = await client.prune_event_documents(indexed_ids)
    log.info("Reindexed %d events, removed %d stale documents", len(indexed_ids), removed)


def _translate(
    exc: MeilisearchApiError,
    action: str,
    *,
    error: type[SearchError],
    retryable: bool,
) -> Exception:
    """Map a rejected request to the error the caller expects."""
    if retryable and (exc.status_code >= 500 or exc.status_code == 409):
        return _RetryableSearchError(f"Meilisearch returned {exc.status_code}: {exc.message}")

    if exc.status_code in (401, 403):
        return error(
            "Meilisearch rejected the master API key. Check BACKEND__SEARCH__MASTER_API_KEY.",
        )

    return error(f"Failed to {action}: {exc.status_code} {exc.message}")


async def _retry[T](
    action: str,
    call: Callable[[], Awaitable[T]],
    *,
    error: type[SearchError],
    retry_timeout: float,
    retry_interval: float,
) -> T:
    """Call ``call`` until it succeeds or the retry deadline passes."""
    deadline = time.monotonic() + retry_timeout

    while True:
        try:
            return await call()
        except _RetryableSearchError as exc:
            if time.monotonic() >= deadline:
                raise error(f"Timed out {action}: {exc}") from exc

            log.warning("Retrying %s: %s", action, exc)
            await anyio.sleep(retry_interval)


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


def _epoch_seconds(value: datetime) -> int:
    """Convert a timestamp to the UNIX seconds Meilisearch sorts and filters."""
    return int(value.timestamp())
