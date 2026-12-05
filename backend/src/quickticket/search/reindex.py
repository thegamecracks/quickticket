"""Rebuilding the events index from the database.

The command and the tests drive :func:`reindex_events`, which reads events in
keyset-paginated batches, builds and writes their documents, and then prunes
the documents whose events are gone. The write-before-prune ordering lives here
so that no caller has to remember it.

"""

import logging
from collections.abc import Collection, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from quickticket.models import Event, EventID
from quickticket.search.client import SearchClient
from quickticket.search.documents import (
    EVENTS_INDEX_SPEC,
    EventDocument,
    select_events_for_documents,
)
from quickticket.search.events import require_index
from quickticket.search.specs import EVENTS_INDEX_UID

__all__ = ("PRUNE_BATCH_SIZE", "REINDEX_BATCH_SIZE", "reindex_events")

log = logging.getLogger(__name__)

REINDEX_BATCH_SIZE = 1000
"""How many events to read from the database and send per indexing batch."""

PRUNE_BATCH_SIZE = 1000
"""How many document IDs to read or delete per prune request."""


async def reindex_events(session: AsyncSession, client: SearchClient) -> None:
    """Rebuild the events index from every event in the database.

    Documents are written before stale ones are pruned, so the index stays
    searchable throughout and a failed run leaves a superset of the correct
    documents rather than an empty index. The remaining race is a sync task
    that read a since-deleted event landing after the prune.

    :param session: The session used to read the events.
    :param client: The seam the documents are written through.
    :raises SearchError: If the index is not provisioned, or Meilisearch rejects
        a document or a task fails.
    """
    await require_index(client)

    indexed_ids: set[str] = set()
    last_id: EventID | None = None
    while True:
        statement = select_events_for_documents().order_by(Event.id).limit(REINDEX_BATCH_SIZE)
        if last_id is not None:
            statement = statement.where(Event.id > last_id)

        events = (await session.scalars(statement)).all()
        if not events:
            break

        await _add(client, events)
        indexed_ids.update(str(event.id) for event in events)
        last_id = events[-1].id
        log.info("Indexed %d events (%d total)", len(events), len(indexed_ids))

    removed = await _prune(client, indexed_ids)
    log.info("Reindexed %d events, removed %d stale documents", len(indexed_ids), removed)


async def _add(client: SearchClient, events: Sequence[Event]) -> None:
    """Build and write one batch of event documents."""
    await client.write_documents(
        EVENTS_INDEX_UID,
        [EventDocument.from_event(event).to_index_document() for event in events],
    )


async def _prune(client: SearchClient, keep_ids: Collection[str]) -> int:
    """Delete the documents whose events are no longer in the database.

    The whole index is read before anything is deleted, because each deletion
    would otherwise shift the offsets of the pages still to read.

    :param client: The seam the documents are read and deleted through.
    :param keep_ids: The IDs of the documents that still have an event.
    :returns: The number of documents deleted.
    :raises SearchDocumentError: If Meilisearch rejects a request or a task fails.

    """
    primary_key = EVENTS_INDEX_SPEC.primary_key
    stale_ids: list[str] = []
    offset = 0
    while True:
        page = await client.read_document_ids(
            EVENTS_INDEX_UID,
            primary_key=primary_key,
            offset=offset,
            limit=PRUNE_BATCH_SIZE,
        )
        stale_ids.extend(document_id for document_id in page.ids if document_id not in keep_ids)
        offset += len(page.ids)
        if not page.ids or offset >= page.total:
            break

    for start in range(0, len(stale_ids), PRUNE_BATCH_SIZE):
        await client.delete_documents(EVENTS_INDEX_UID, stale_ids[start : start + PRUNE_BATCH_SIZE])

    return len(stale_ids)
