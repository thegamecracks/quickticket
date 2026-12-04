"""Meilisearch access, provisioning specs, and event search documents.

All Meilisearch access goes through :class:`SearchClient`, which owns the SDK
client and translates its errors.

:class:`EventDocument` is the one declaration of what the ``events`` index
stores: the index settings and the eager-load chain are derived from it.
:mod:`quickticket.search.specs` describes the key and indexes the CLI
provisions, and :func:`reindex_events` rebuilds the events index from the
database.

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
    EventDocument,
    load_event_for_document,
    select_events_for_documents,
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
    "EventDocument",
    "SearchClient",
    "SearchError",
    "SearchIndexError",
    "SearchIndexSpec",
    "SearchKeyError",
    "SearchKeySpec",
    "load_event_for_document",
    "reindex_events",
    "select_events_for_documents",
)
