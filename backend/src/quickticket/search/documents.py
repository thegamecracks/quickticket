"""The event search document and the index settings derived from it.

:class:`EventDocument` is the one declaration of what the ``events`` index
stores. Meilisearch's searchable, filterable, and sortable attributes are
derived from the fields marked with :data:`SEARCHABLE`, :data:`FILTERABLE`, and
:data:`SORTABLE`, and the index's primary key from the field marked with
:data:`PRIMARY_KEY`, so the settings cannot drift from the document.

The eager-load chain the document needs lives here too, next to the fields that
read it, so callers cannot forget to load the venue or its organization.

"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any

from meilisearch_python_sdk.models.settings import MeilisearchSettings
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from quickticket.models import Currency, Event, EventID, Point, Venue
from quickticket.search.specs import EVENTS_INDEX_UID, SearchIndexSpec

__all__ = (
    "EVENTS_INDEX_SPEC",
    "SEARCH_INDEX_SPECS",
    "EventDocument",
    "load_event_for_document",
    "select_events_for_documents",
)


@dataclass(frozen=True, kw_only=True)
class _Attribute:
    """How Meilisearch may use a document field."""

    searchable: bool = False
    """Whether the field is searched by default."""
    filterable: bool = False
    """Whether the field can be filtered on."""
    sortable: bool = False
    """Whether the field can be sorted on."""
    primary_key: bool = False
    """Whether the field identifies the document."""


SEARCHABLE = _Attribute(searchable=True)
"""Marks a field Meilisearch searches by default."""

FILTERABLE = _Attribute(filterable=True)
"""Marks a field Meilisearch accepts filters on."""

SORTABLE = _Attribute(sortable=True)
"""Marks a field Meilisearch accepts sorts on."""

PRIMARY_KEY = _Attribute(primary_key=True)
"""Marks the field Meilisearch uses as the index's primary key."""


class _DocumentModel(BaseModel):
    """A model whose fields are attributes of a search document.

    Undeclared fields are rejected, so a document that gains an attribute
    without gaining a field fails validation instead of silently indexing it.

    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class TicketPriceDocument(_DocumentModel):
    """The ticket price embedded in an event document."""

    amount: Annotated[int, FILTERABLE, SORTABLE]
    currency: Currency


class VenueDocument(_DocumentModel):
    """The venue embedded in an event document."""

    id: Annotated[str, FILTERABLE]
    display_name: Annotated[str, SEARCHABLE]
    category: Annotated[str, FILTERABLE]
    location_name: Annotated[str, SEARCHABLE, FILTERABLE]
    location_coords: Point | None = None


class OrganizationDocument(_DocumentModel):
    """The organization embedded in an event document."""

    id: Annotated[str, FILTERABLE]
    display_name: Annotated[str, SEARCHABLE]


class EventDocument(_DocumentModel):
    """The search document Meilisearch stores for an event.

    Venue and organization details are embedded so clients can filter and
    display results without joining against the API. A change to those rows
    therefore leaves this document stale until the event is next synced.

    """

    id: Annotated[str, PRIMARY_KEY]
    created_at: Annotated[int, SORTABLE]
    display_name: Annotated[str, SEARCHABLE]
    description: Annotated[str, SEARCHABLE]
    category: Annotated[str, SEARCHABLE, FILTERABLE]
    starts_at: Annotated[int, FILTERABLE, SORTABLE]
    ends_at: Annotated[int, FILTERABLE]
    ticket_price: TicketPriceDocument
    max_attendees: Annotated[int, FILTERABLE]
    venue: VenueDocument
    organization: OrganizationDocument
    geo: Annotated[Point | None, FILTERABLE] = Field(default=None, alias="_geo")

    @classmethod
    def from_event(cls, event: Event) -> EventDocument:
        """Build the document for an event.

        The event's venue and organization must already be loaded; use
        :func:`load_event_for_document` or :func:`select_events_for_documents`
        to read events with everything this needs.

        """
        venue = event.venue
        return cls(
            id=str(event.id),
            created_at=_epoch_seconds(event.created_at),
            display_name=event.display_name,
            description=event.description,
            category=event.category,
            starts_at=_epoch_seconds(event.starts_at),
            ends_at=_epoch_seconds(event.ends_at),
            ticket_price=TicketPriceDocument.model_validate(event.ticket_price.model_dump()),
            max_attendees=event.max_attendees,
            venue=VenueDocument(
                id=str(venue.id),
                display_name=venue.display_name,
                category=venue.category,
                location_name=venue.location_name,
                location_coords=venue.location_coords,
            ),
            organization=OrganizationDocument(
                id=str(venue.organization.id),
                display_name=venue.organization.display_name,
            ),
            geo=venue.location_coords,
        )

    def to_index_document(self) -> dict[str, Any]:
        """Serialize the document to the JSON Meilisearch stores."""
        document = self.model_dump(mode="json", by_alias=True)
        if self.geo is None:
            # Meilisearch only accepts coordinates in its reserved top-level field.
            document.pop("_geo", None)
        return document


@dataclass(frozen=True, kw_only=True)
class _DocumentAttributes:
    """The Meilisearch attributes derived from a document declaration."""

    searchable: tuple[str, ...]
    filterable: tuple[str, ...]
    sortable: tuple[str, ...]
    primary_key: str


def _iter_attributes(
    model: type[_DocumentModel],
    *,
    prefix: str = "",
) -> Iterator[tuple[str, _Attribute]]:
    """Yield every document path and how Meilisearch may use it."""
    for name, field in model.model_fields.items():
        path = f"{prefix}{field.serialization_alias or field.alias or name}"
        marks = [mark for mark in field.metadata if isinstance(mark, _Attribute)]
        yield (
            path,
            _Attribute(
                searchable=any(mark.searchable for mark in marks),
                filterable=any(mark.filterable for mark in marks),
                sortable=any(mark.sortable for mark in marks),
                primary_key=any(mark.primary_key for mark in marks),
            ),
        )
        if isinstance(field.annotation, type) and issubclass(field.annotation, _DocumentModel):
            yield from _iter_attributes(field.annotation, prefix=f"{path}.")


def _collect_attributes(model: type[_DocumentModel]) -> _DocumentAttributes:
    """Collect a document's Meilisearch attributes from its marked fields."""
    searchable: list[str] = []
    filterable: list[str] = []
    sortable: list[str] = []
    primary_key: str | None = None
    for path, attribute in _iter_attributes(model):
        if attribute.searchable:
            searchable.append(path)
        if attribute.filterable:
            filterable.append(path)
        if attribute.sortable:
            sortable.append(path)
        if attribute.primary_key:
            primary_key = path

    if primary_key is None:
        raise TypeError(f"{model.__name__} does not declare a primary key field")

    return _DocumentAttributes(
        searchable=tuple(searchable),
        filterable=tuple(filterable),
        sortable=tuple(sortable),
        primary_key=primary_key,
    )


_EVENT_DOCUMENT_ATTRIBUTES = _collect_attributes(EventDocument)
"""How Meilisearch may use each path in :class:`EventDocument`."""

EVENTS_INDEX_SPEC = SearchIndexSpec(
    uid=EVENTS_INDEX_UID,
    primary_key=_EVENT_DOCUMENT_ATTRIBUTES.primary_key,
    settings=MeilisearchSettings(
        searchable_attributes=list(_EVENT_DOCUMENT_ATTRIBUTES.searchable),
        filterable_attributes=list(_EVENT_DOCUMENT_ATTRIBUTES.filterable),
        sortable_attributes=list(_EVENT_DOCUMENT_ATTRIBUTES.sortable),
    ),
)
"""The index holding event documents."""

SEARCH_INDEX_SPECS = (EVENTS_INDEX_SPEC,)
"""The indexes QuickTicket provisions."""

_EVENT_DOCUMENT_OPTIONS = (contains_eager(Event.venue).contains_eager(Venue.organization),)
"""The relationships a document reads, read from the joined rows."""


def select_events_for_documents() -> Select[Event]:
    """Build a statement selecting events with the relationships their documents embed.

    ``contains_eager()`` reads the venue and organization from the joined rows,
    so a batch of documents costs one query instead of three. Both
    relationships are many-to-one, so the joins cannot duplicate or drop an
    event row and any LIMIT stays exact.
    """
    return (
        select(Event).join(Event.venue).join(Venue.organization).options(*_EVENT_DOCUMENT_OPTIONS)
    )


async def load_event_for_document(
    session: AsyncSession,
    event_id: EventID,
) -> Event | None:
    """Read an event with the relationships its document embeds.

    :param session: The session used to read the event.
    :param event_id: The ID of the event to read.
    :returns: The event, or ``None`` if it does not exist.

    """
    return await session.scalar(select_events_for_documents().where(Event.id == event_id))


def _epoch_seconds(value: datetime) -> int:
    """Convert a timestamp to the UNIX seconds Meilisearch sorts and filters."""
    return int(value.timestamp())
