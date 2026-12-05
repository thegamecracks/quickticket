"""Syncing event search documents from the task queue.

The events index is derived state: every document is rebuilt from the database
and written whole, so a sync that runs twice, late, or after a deletion
converges on the same index. Nothing here decides what a document contains;
that is :mod:`quickticket.search.documents`. Rebuilding the whole index is
:func:`quickticket.search.reindex.reindex_events`.

"""

from dataclasses import dataclass

from quickticket.models import Event, EventID
from quickticket.search.client import SearchClient, SearchIndexError
from quickticket.search.documents import EventDocument
from quickticket.search.specs import EVENTS_INDEX_UID

__all__ = ("EventIndex", "require_index")


async def require_index(client: SearchClient) -> None:
    """Ensure the events index exists before documents are written.

    Meilisearch creates an index from the first document it receives, which
    would leave it without the settings ``search init-indexes`` applies.
    Refusing here keeps provisioning in one command.

    Existence is as far as this can check: Meilisearch does not record how an
    index was created, and the primary key it infers matches the spec, so an
    index created by hand would pass. Applying the settings is
    ``init-indexes``' job.

    :param client: The seam the index is read through.
    :raises SearchIndexError: If the index is missing.

    """
    index = await client.find_index(EVENTS_INDEX_UID)
    if index is None:
        raise SearchIndexError(
            f"The {EVENTS_INDEX_UID!r} index does not exist. "
            "Run `quickticket search init-indexes` first.",
        )


@dataclass(kw_only=True, repr=False)
class EventIndex:
    """The task queue's write side of the events search index."""

    client: SearchClient

    async def sync(self, event: Event) -> None:
        """Add or replace an event's search document.

        Meilisearch replaces the whole document, so a document built from the
        event's current state is correct regardless of when the task runs.

        :param event: The event to write, with its venue and organization loaded.
        :raises SearchIndexError: If the events index is not provisioned.
        :raises SearchDocumentError: If Meilisearch rejects the document.

        """
        await require_index(self.client)
        await self.client.write_documents(
            EVENTS_INDEX_UID,
            [EventDocument.from_event(event).to_index_document()],
        )

    async def delete(self, event_id: EventID) -> None:
        """Remove an event's search document, if it has one.

        :param event_id: The ID of the document to remove.
        :raises SearchDocumentError: If Meilisearch rejects the deletion.

        """
        await self.client.delete_document(EVENTS_INDEX_UID, str(event_id))
