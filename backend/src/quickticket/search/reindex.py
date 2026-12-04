"""Rebuilding the events index from the database.

The command and the tests drive :func:`reindex_events`, which reads events in
keyset-paginated batches, writes their documents, and then prunes the documents
whose events are gone.

"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from quickticket.models import Event, EventID, Venue
from quickticket.search.client import SearchClient
from quickticket.search.documents import build_event_document

__all__ = ("REINDEX_BATCH_SIZE", "reindex_events")

log = logging.getLogger(__name__)

REINDEX_BATCH_SIZE = 1000
"""How many events to read from the database and send per indexing batch."""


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
