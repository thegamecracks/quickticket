"""Writing event search documents to the ``events`` index.

The events index is derived state: every document is rebuilt from the database
and written whole, so a sync that runs twice, late, or after a deletion
converges on the same index. Nothing here decides what a document contains;
that is :mod:`quickticket.search.documents`.

"""

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from quickticket.models import Event, EventID
from quickticket.search.client import SearchClient, SearchIndexError
from quickticket.search.documents import EVENTS_INDEX_SPEC, EventDocument
from quickticket.search.specs import EVENTS_INDEX_UID

__all__ = ("DOCUMENT_BATCH_SIZE", "EventIndex")

log = logging.getLogger(__name__)

DOCUMENT_BATCH_SIZE = 1000
"""How many documents to read or delete per Meilisearch request."""


@dataclass(kw_only=True, repr=False)
class EventIndex:
    """The write side of the events search index."""

    client: SearchClient

    async def sync(self, event: Event) -> None:
        """Add or replace an event's search document.

        Meilisearch replaces the whole document, so a document built from the
        event's current state is correct regardless of when the task runs.

        :param event: The event to write, with its venue and organization loaded.
        :raises SearchIndexError: If the events index is not provisioned.
        :raises SearchDocumentError: If Meilisearch rejects the document.

        """
        await self.require()
        await self.client.write_documents(
            EVENTS_INDEX_UID,
            [EventDocument.from_event(event).to_index_document()],
        )

    async def require(self) -> None:
        """Ensure the events index exists before documents are written.

        Meilisearch creates an index from the first document it receives, which
        would leave it without the settings ``search init-indexes`` applies.
        Refusing here keeps provisioning in one command.

        Existence is as far as this can check: Meilisearch does not record how
        an index was created, and the primary key it infers matches the spec, so
        an index created by hand would pass. Applying the settings is
        ``init-indexes``' job.

        :raises SearchIndexError: If the index is missing.

        """
        index = await self.client.find_index(EVENTS_INDEX_UID)
        if index is None:
            raise SearchIndexError(
                f"The {EVENTS_INDEX_UID!r} index does not exist. "
                "Run `quickticket search init-indexes` first.",
            )

    async def add(self, documents: Sequence[dict[str, Any]]) -> None:
        """Add or replace a batch of event search documents.

        :param documents: The documents built by :meth:`EventDocument.to_index_document`.
        :raises SearchIndexError: If the events index is not provisioned.
        :raises SearchDocumentError: If Meilisearch rejects the documents or their task fails.

        """
        await self.require()
        await self.client.write_documents(EVENTS_INDEX_UID, documents)

    async def delete(self, event_id: EventID) -> None:
        """Remove an event's search document, if it has one.

        :param event_id: The ID of the document to remove.
        :raises SearchDocumentError: If Meilisearch rejects the deletion.

        """
        await self.client.delete_document(EVENTS_INDEX_UID, str(event_id))

    async def delete_many(self, event_ids: Sequence[str]) -> None:
        """Remove a batch of event search documents.

        :param event_ids: The IDs of the documents to remove.
        :raises SearchDocumentError: If Meilisearch rejects the deletion or its task fails.

        """
        await self.client.delete_documents(EVENTS_INDEX_UID, event_ids)

    async def prune(self, keep_ids: Collection[str]) -> int:
        """Delete the documents whose events are no longer in the database.

        The whole index is read before anything is deleted, because each
        deletion would otherwise shift the offsets of the pages still to read.

        :param keep_ids: The IDs of the documents that still have an event.
        :returns: The number of documents deleted.
        :raises SearchIndexError: If the events index is not provisioned.
        :raises SearchDocumentError: If Meilisearch rejects a request or a task fails.

        """
        await self.require()
        primary_key = EVENTS_INDEX_SPEC.primary_key
        stale_ids: list[str] = []
        offset = 0
        while True:
            page = await self.client.read_document_ids(
                EVENTS_INDEX_UID,
                primary_key=primary_key,
                offset=offset,
                limit=DOCUMENT_BATCH_SIZE,
            )
            stale_ids.extend(document_id for document_id in page.ids if document_id not in keep_ids)
            offset += len(page.ids)
            if not page.ids or offset >= page.total:
                break

        for start in range(0, len(stale_ids), DOCUMENT_BATCH_SIZE):
            await self.delete_many(stale_ids[start : start + DOCUMENT_BATCH_SIZE])

        return len(stale_ids)
