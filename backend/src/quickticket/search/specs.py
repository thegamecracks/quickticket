"""Provisioning specs for the search-only key and the search indexes.

The CLI reconciles Meilisearch with these specs. :class:`SearchKeySpec` pins
the key's UID so its value stays stable across restarts, and
:class:`SearchIndexSpec` carries the primary key and settings an index is
created with.

"""

from dataclasses import dataclass

from meilisearch_python_sdk.models.client import KeyCreate
from meilisearch_python_sdk.models.settings import MeilisearchSettings

__all__ = (
    "DEFAULT_SEARCH_KEY_SPEC",
    "EVENTS_INDEX_UID",
    "SEARCH_KEY_ACTIONS",
    "SEARCH_KEY_DESCRIPTION",
    "SEARCH_KEY_INDEXES",
    "SEARCH_KEY_NAME",
    "SEARCH_KEY_UID",
    "SearchIndexSpec",
    "SearchKeySpec",
)

SEARCH_KEY_UID = "00000000-0000-4000-8000-000000000000"
"""The UID identifying the search-only key managed by QuickTicket.

Meilisearch derives a key's value from its UID and the master key, so a fixed
UID keeps the value stable across restarts and lets every worker share it.

"""

SEARCH_KEY_NAME = "QuickTicket search key"
"""The name of the search-only key managed by QuickTicket."""

SEARCH_KEY_DESCRIPTION = "QuickTicket search-only key"
"""The description of the search-only key managed by QuickTicket."""

SEARCH_KEY_ACTIONS = ("search",)
"""The Meilisearch actions granted to the search-only key."""

EVENTS_INDEX_UID = "events"
"""The uid of the index holding event documents."""

SEARCH_KEY_INDEXES = (EVENTS_INDEX_UID, "venues", "organizations")
"""The indexes the search-only key may search."""


class _KeyCreate(KeyCreate):
    """A key creation request that also carries the key's UID.

    The SDK's ``KeyCreate`` omits ``uid``, which Meilisearch otherwise
    generates. QuickTicket has to choose it, because the key's value is derived
    from it.

    """

    uid: str


@dataclass(frozen=True, kw_only=True)
class SearchKeySpec:
    """The desired definition of the search-only API key."""

    uid: str = SEARCH_KEY_UID
    """The UID identifying the key."""
    name: str = SEARCH_KEY_NAME
    """The name shown in Meilisearch."""
    description: str = SEARCH_KEY_DESCRIPTION
    """The description shown in Meilisearch."""
    actions: tuple[str, ...] = SEARCH_KEY_ACTIONS
    """The actions the key may perform."""
    indexes: tuple[str, ...] = SEARCH_KEY_INDEXES
    """The indexes the key may access."""

    def to_create(self) -> KeyCreate:
        """Build the request that creates this key."""
        return _KeyCreate(
            uid=self.uid,
            name=self.name,
            description=self.description,
            actions=list(self.actions),
            indexes=list(self.indexes),
            expires_at=None,
        )


DEFAULT_SEARCH_KEY_SPEC = SearchKeySpec()
"""The search-only key QuickTicket manages."""


@dataclass(frozen=True, kw_only=True)
class SearchIndexSpec:
    """The desired definition of a search index."""

    uid: str
    """The uid identifying the index."""
    primary_key: str = "id"
    """The document attribute used as the primary key."""
    settings: MeilisearchSettings
    """The index settings, applied after the index is created."""
