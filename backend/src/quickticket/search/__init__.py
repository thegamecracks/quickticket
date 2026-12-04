"""Meilisearch access, provisioning specs, and event search documents.

All Meilisearch access goes through :class:`SearchClient`, which owns the SDK
client and translates its errors.

The specs defined here describe the key and indexes the CLI provisions,
:func:`build_event_document` builds the documents the sync task writes, and
:func:`reindex_events` rebuilds the events index from the database.

"""

from quickticket.search.client import (
    CLIENT_TIMEOUT,
    DOCUMENT_BATCH_SIZE,
    INDEX_TASK_TIMEOUT_MS,
    PROVISION_TASK_TIMEOUT_MS,
    SearchClient,
    SearchError,
    SearchIndexError,
    SearchKeyError,
)
from quickticket.search.documents import (
    EVENTS_INDEX_SPEC,
    SEARCH_INDEX_SPECS,
    build_event_document,
)
from quickticket.search.reindex import REINDEX_BATCH_SIZE, reindex_events
from quickticket.search.specs import (
    DEFAULT_SEARCH_KEY_SPEC,
    EVENTS_INDEX_UID,
    SEARCH_KEY_ACTIONS,
    SEARCH_KEY_DESCRIPTION,
    SEARCH_KEY_INDEXES,
    SEARCH_KEY_NAME,
    SEARCH_KEY_UID,
    SearchIndexSpec,
    SearchKeySpec,
)

__all__ = (
    "CLIENT_TIMEOUT",
    "DEFAULT_SEARCH_KEY_SPEC",
    "DOCUMENT_BATCH_SIZE",
    "EVENTS_INDEX_SPEC",
    "EVENTS_INDEX_UID",
    "INDEX_TASK_TIMEOUT_MS",
    "PROVISION_TASK_TIMEOUT_MS",
    "REINDEX_BATCH_SIZE",
    "SEARCH_INDEX_SPECS",
    "SEARCH_KEY_ACTIONS",
    "SEARCH_KEY_DESCRIPTION",
    "SEARCH_KEY_INDEXES",
    "SEARCH_KEY_NAME",
    "SEARCH_KEY_UID",
    "SearchClient",
    "SearchError",
    "SearchIndexError",
    "SearchIndexSpec",
    "SearchKeyError",
    "SearchKeySpec",
    "build_event_document",
    "reindex_events",
)
