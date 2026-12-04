"""QuickTicket's policies over the Meilisearch request seam.

Every request goes through :class:`quickticket.search.request.SearchRequest`,
which owns the SDK client, retries transient failures, waits for enqueued
tasks, and translates what is left into an error. :class:`SearchClient` is what
QuickTicket does with that: reading and provisioning the search-only key,
provisioning indexes, and writing event documents.

"""

import logging
from collections.abc import AsyncGenerator, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Self

from meilisearch_python_sdk.models.client import Key, KeyUpdate
from meilisearch_python_sdk.models.documents import DocumentsInfo
from meilisearch_python_sdk.models.index import IndexInfo

from quickticket.models import Event, EventID
from quickticket.search.documents import (
    EVENTS_INDEX_SPEC,
    SEARCH_INDEX_SPECS,
    EventDocument,
)
from quickticket.search.request import (
    RetryPolicy,
    SearchError,
    SearchIndexError,
    SearchKeyError,
    SearchRequest,
)
from quickticket.search.specs import (
    DEFAULT_SEARCH_KEY_SPEC,
    EVENTS_INDEX_UID,
    SEARCH_KEY_UID,
    SearchIndexSpec,
    SearchKeySpec,
)
from quickticket.settings import SearchSettings

__all__ = (
    "DOCUMENT_BATCH_SIZE",
    "SearchClient",
)

log = logging.getLogger(__name__)

DOCUMENT_BATCH_SIZE = 1000
"""How many documents to read or delete per Meilisearch request."""


@dataclass(kw_only=True, repr=False)
class SearchClient:
    """QuickTicket's policies over an authenticated Meilisearch connection.

    The connection and its retry policy belong to the seam this wraps, so a
    client built with :meth:`from_settings` and one built with
    :data:`~quickticket.search.request.NO_RETRY` share every method and differ
    only in how hard they try.

    """

    request: SearchRequest

    @classmethod
    @asynccontextmanager
    async def from_settings(
        cls,
        settings: SearchSettings,
        *,
        retry: RetryPolicy | None = None,
    ) -> AsyncGenerator[Self]:
        """Open a client for the configured Meilisearch instance."""
        async with SearchRequest.open(settings, retry=retry) as request:
            yield cls(request=request)

    async def fetch_key(self, uid: str = SEARCH_KEY_UID) -> str:
        """Read the value of the search-only API key.

        :raises SearchKeyError: If the key cannot be read.

        """
        key = await self.request.attempt(
            "get API key",
            lambda: self.request.client.get_key(uid),
            error=SearchKeyError,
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
    ) -> None:
        """Create or reconcile the search-only API key.

        Meilisearch generates a key's value from its UID and the master key,
        and it refuses to change a key's permissions after creation. This
        reuses the key with the given UID when its permissions already match,
        recreates it when they do not, and only updates its name and
        description in place.

        :raises SearchKeyError: If the key cannot be provisioned.

        """
        key = await self._read_key(spec.uid)
        if key is not None and not _same_permissions(key, spec):
            log.info("Replacing search-only API key because its permissions changed")
            await self.request.attempt(
                "delete API key",
                lambda: self.request.client.delete_key(spec.uid),
                error=SearchKeyError,
                missing_ok=True,
            )
            key = None

        if key is None:
            if await self._create_key(spec):
                log.info("Provisioned search-only API key (uid=%s)", spec.uid)
                return

            # A concurrent provisioner created the key first, so reconcile
            # against what it wrote instead of replacing it.
            key = await self._read_key(spec.uid)
            if key is None:
                raise SearchKeyError(
                    f"The search-only API key {spec.uid!r} disappeared while provisioning",
                )

        if key.name != spec.name or key.description != spec.description:
            await self.request.attempt(
                "update API key",
                lambda: self.request.client.update_key(
                    KeyUpdate(key=spec.uid, name=spec.name, description=spec.description),
                ),
                error=SearchKeyError,
            )
            log.info("Updated search-only API key metadata (uid=%s)", spec.uid)

        log.info("Search-only API key is up to date (uid=%s)", spec.uid)

    async def provision_indexes(
        self,
        *,
        specs: Sequence[SearchIndexSpec] = SEARCH_INDEX_SPECS,
    ) -> None:
        """Create each search index and apply its settings.

        Meilisearch reindexes every document in an index when its searchable,
        filterable, or sortable attributes change, so settings are applied here
        rather than by the tasks that sync individual documents.

        :raises SearchIndexError: If an index cannot be provisioned.

        """
        for spec in specs:
            await self._provision_index(spec)
            log.info("Search index %s is up to date", spec.uid)

    async def index_event(self, event: Event) -> None:
        """Add or replace an event's search document.

        Meilisearch replaces the whole document, so a document built from the
        event's current state is correct regardless of when the task runs.

        :raises SearchError: If Meilisearch rejects the document.

        """
        await self.request.submit(
            "index event",
            lambda: self.request.client.index(EVENTS_INDEX_UID).add_documents(
                [EventDocument.from_event(event).to_index_document()],
            ),
        )

    async def require_event_index(self) -> None:
        """Ensure the events index exists before documents are written.

        Meilisearch creates an index from the first document it receives, which
        would leave the index without the settings ``search init-indexes``
        applies. Refusing here keeps provisioning in one command.

        :raises SearchError: If the index is missing.
        """
        index = await self.request.attempt(
            "get index",
            lambda: self.request.client.get_raw_index(EVENTS_INDEX_UID),
        )
        if index is None:
            raise SearchError(
                f"The {EVENTS_INDEX_UID!r} index does not exist. "
                "Run `quickticket search init-indexes` first.",
            )

    async def add_event_documents(self, documents: Sequence[dict[str, Any]]) -> None:
        """Add or replace a batch of event search documents.

        :param documents: The documents built by :meth:`EventDocument.to_index_document`.
        :raises SearchError: If Meilisearch rejects the documents or their task fails.
        """
        await self.request.submit(
            "index event documents",
            lambda: self.request.client.index(EVENTS_INDEX_UID).add_documents(
                list(documents),
            ),
        )

    async def delete_event_document(self, event_id: EventID) -> None:
        """Remove an event's search document, if it has one.

        :raises SearchError: If Meilisearch rejects the deletion.

        """
        await self.request.submit(
            "delete event document",
            lambda: self.request.client.index(EVENTS_INDEX_UID).delete_document(
                str(event_id),
            ),
            missing_ok=True,
        )

    async def delete_event_documents(self, event_ids: Sequence[str]) -> None:
        """Remove a batch of event search documents.

        :param event_ids: The IDs of the documents to remove.
        :raises SearchError: If Meilisearch rejects the deletion or its task fails.
        """
        await self.request.submit(
            "delete event documents",
            lambda: self.request.client.index(EVENTS_INDEX_UID).delete_documents(
                list(event_ids),
            ),
        )

    async def prune_event_documents(self, keep_ids: Collection[str]) -> int:
        """Delete the documents whose events are no longer in the database.

        The whole index is read before anything is deleted, because each
        deletion would otherwise shift the offsets of the pages still to read.

        :param keep_ids: The IDs of the documents that still have an event.
        :returns: The number of documents deleted.
        :raises SearchError: If Meilisearch rejects a request or a task fails.
        """
        primary_key = EVENTS_INDEX_SPEC.primary_key
        stale_ids: list[str] = []
        offset = 0
        while True:
            page = await self.request.attempt(
                "list event documents",
                lambda offset=offset: self.request.client.index(
                    EVENTS_INDEX_UID,
                ).get_documents(
                    fields=[primary_key],
                    offset=offset,
                    limit=DOCUMENT_BATCH_SIZE,
                ),
            )
            assert isinstance(page, DocumentsInfo)
            stale_ids.extend(
                str(document[primary_key])
                for document in page.results
                if str(document[primary_key]) not in keep_ids
            )
            offset += len(page.results)
            if not page.results or offset >= page.total:
                break

        for start in range(0, len(stale_ids), DOCUMENT_BATCH_SIZE):
            await self.delete_event_documents(stale_ids[start : start + DOCUMENT_BATCH_SIZE])

        return len(stale_ids)

    async def _read_key(self, uid: str) -> Key | None:
        return await self.request.attempt(
            "get API key",
            lambda: self.request.client.get_key(uid),
            error=SearchKeyError,
            missing_ok=True,
        )

    async def _create_key(self, spec: SearchKeySpec) -> bool:
        """Create the key, returning False when a concurrent caller won the race."""
        key = await self.request.attempt(
            "create API key",
            lambda: self.request.client.create_key(spec.to_create()),
            error=SearchKeyError,
            conflict_ok=True,
        )
        return key is not None

    async def _read_index(self, uid: str) -> IndexInfo | None:
        return await self.request.attempt(
            "get index",
            lambda: self.request.client.get_raw_index(uid),
            error=SearchIndexError,
        )

    async def _provision_index(self, spec: SearchIndexSpec) -> None:
        info = await self._read_index(spec.uid)
        if info is None:
            created = await self.request.attempt(
                "create index",
                lambda: self.request.client.create_index(
                    spec.uid,
                    spec.primary_key,
                    wait=False,
                ),
                error=SearchIndexError,
                conflict_ok=True,
            )
            if created is not None:
                log.info("Created search index %s", spec.uid)
            else:
                # A concurrent provisioner created the index first, so check
                # what it wrote before applying the settings.
                info = await self._read_index(spec.uid)
                if info is None:
                    raise SearchIndexError(
                        f"Index {spec.uid!r} disappeared while it was provisioned",
                    )

        if info is not None:
            _check_index(info, spec)

        await self.request.submit(
            "update index settings",
            lambda: self.request.client.index(spec.uid).update_settings(spec.settings),
            error=SearchIndexError,
        )


def _same_permissions(key: Key, spec: SearchKeySpec) -> bool:
    return set(key.actions) == set(spec.actions) and set(key.indexes) == set(spec.indexes)


def _check_index(info: IndexInfo, spec: SearchIndexSpec) -> None:
    if info.uid != spec.uid:
        raise SearchIndexError(
            f"Meilisearch returned index {info.uid!r}, expected {spec.uid!r}",
        )

    if info.primary_key != spec.primary_key:
        raise SearchIndexError(
            f"Index {spec.uid!r} has primary key {info.primary_key!r}, "
            f"expected {spec.primary_key!r}. Delete the index to recreate it.",
        )
