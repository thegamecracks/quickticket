"""The types the search seam returns.

Nothing here is ever accepted as an argument. An input type belongs next to the
operation that takes it, such as :class:`~quickticket.search.specs.SearchKeySpec`
and :class:`~quickticket.search.specs.SearchIndexSpec`, so this module stays the
one place a caller looks for what came back from Meilisearch.

"""

from dataclasses import dataclass
from typing import Literal

__all__ = ("DocumentPage", "SearchIndex", "SearchKey", "TaskStatus")


@dataclass(frozen=True)
class SearchKey:
    """The search-only API key, as Meilisearch reports it."""

    uid: str
    """The UID identifying the key."""
    name: str | None
    """The name shown in Meilisearch, if one is set."""
    description: str | None
    """The description shown in Meilisearch, if one is set."""
    actions: tuple[str, ...]
    """The actions the key may perform."""
    indexes: tuple[str, ...]
    """The indexes the key may access."""
    value: str
    """The secret clients authenticate with."""


@dataclass(frozen=True)
class SearchIndex:
    """An index, as Meilisearch reports it."""

    uid: str
    """The UID identifying the index."""
    primary_key: str | None
    """The document attribute Meilisearch uses as the primary key."""


@dataclass(frozen=True)
class TaskStatus:
    """How an enqueued Meilisearch task ended."""

    status: Literal["succeeded", "failed", "canceled"]
    detail: str | None = None


@dataclass(frozen=True)
class DocumentPage:
    """A page of document IDs read from an index."""

    ids: tuple[str, ...]
    """The IDs on this page, in the order the index returned them."""
    total: int
    """How many documents the index holds in total."""
