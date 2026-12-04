"""The events index spec and the documents the sync tasks write.

The index settings describe the key and index the CLI provisions, and
:func:`build_event_document` builds the documents the sync task writes.

"""

from datetime import datetime
from typing import Any

from meilisearch_python_sdk.models.settings import MeilisearchSettings

from quickticket.models import Event
from quickticket.search.specs import EVENTS_INDEX_UID, SearchIndexSpec

__all__ = (
    "EVENTS_INDEX_SPEC",
    "SEARCH_INDEX_SPECS",
    "build_event_document",
)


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
