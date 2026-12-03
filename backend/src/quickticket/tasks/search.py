"""Background tasks that keep event search documents in sync with the database.

The task re-reads the event instead of trusting its arguments, so duplicate or
reordered dispatches converge on the current state, and an event that no longer
exists is removed from the index by the same path.

"""

import logging

from asynctasq import task
from fastapi_injectable import injectable
from sqlalchemy.orm import selectinload

from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.state import SettingsDep
from quickticket.models import Event, EventID, Venue
from quickticket.search import SearchClient

log = logging.getLogger(__name__)


@task(queue="low-priority")
@injectable
async def sync_event(
    event_id: EventID,
    session: AsyncSessionDep,
    settings: SettingsDep,
) -> None:
    """Sync an event's search document with the event's current state.

    The document is built from the database rather than from the task's
    arguments, so duplicate or reordered tasks still converge on the latest
    state. An event that no longer exists is removed from the index, which
    also makes the task safe to dispatch for deletions.

    """
    if settings.search is None:
        log.debug("Search is not configured, skipping event sync (event_id=%s)", event_id)
        return

    event = await session.get(
        Event,
        event_id,
        options=[selectinload(Event.venue).selectinload(Venue.organization)],
    )
    async with SearchClient.from_settings(settings.search) as client:
        if event is None:
            await client.delete_event_document(event_id)
            return

        await client.index_event(event)
