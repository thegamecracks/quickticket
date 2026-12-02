import logging

from asynctasq import task
from fastapi_injectable import injectable
from sqlalchemy.orm import selectinload

from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.state import HTTPClientDep, SettingsDep
from quickticket.models import Event, EventID, Venue
from quickticket.search import delete_event_document, index_event

log = logging.getLogger(__name__)


@task(queue="low-priority")
@injectable
async def sync_event(
    event_id: EventID,
    session: AsyncSessionDep,
    settings: SettingsDep,
    client: HTTPClientDep,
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

    url = str(settings.search.url)
    master_api_key = settings.search.master_api_key.get_secret_value()

    event = await session.get(
        Event,
        event_id,
        options=[selectinload(Event.venue).selectinload(Venue.organization)],
    )
    if event is None:
        await delete_event_document(
            client,
            url=url,
            master_api_key=master_api_key,
            event_id=event_id,
        )
        return

    await index_event(
        client,
        url=url,
        master_api_key=master_api_key,
        event=event,
    )
