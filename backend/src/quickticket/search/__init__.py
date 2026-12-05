"""Meilisearch access, provisioning specs, and event search documents.

Every request to Meilisearch goes through :class:`SearchClient`, the seam that
owns the operations QuickTicket sends, retries transient failures, waits for
enqueued tasks, and translates what is left into :class:`SearchError`. The
Meilisearch calls themselves go through an internal
:class:`~quickticket.search._backends.SearchBackend`, whose SDK adapter and test
fake both implement it. Two policies sit over the seam:
:class:`SearchProvisioner` reconciles the search-only key and the indexes the
CLI provisions, and :class:`EventIndex` writes event documents.

:class:`EventDocument` is the one declaration of what the ``events`` index
stores: the index settings and the eager-load chain are derived from it.
:mod:`quickticket.search.specs` describes the key and indexes the CLI
provisions, and :func:`reindex_events` rebuilds the events index from the
database.

"""

from quickticket.search._backends import REQUEST_TIMEOUT
from quickticket.search.client import (
    NO_RETRY,
    RETRY_DEADLINE,
    RETRY_INTERVAL,
    TASK_TIMEOUT,
    RetryPolicy,
    SearchClient,
    SearchDocumentError,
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
from quickticket.search.events import DOCUMENT_BATCH_SIZE, EventIndex
from quickticket.search.provision import SearchProvisioner
from quickticket.search.reindex import REINDEX_BATCH_SIZE, reindex_events
from quickticket.search.results import DocumentPage, SearchIndex, SearchKey, TaskStatus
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
    "DEFAULT_SEARCH_KEY_SPEC",
    "DOCUMENT_BATCH_SIZE",
    "EVENTS_INDEX_SPEC",
    "EVENTS_INDEX_UID",
    "NO_RETRY",
    "REINDEX_BATCH_SIZE",
    "REQUEST_TIMEOUT",
    "RETRY_DEADLINE",
    "RETRY_INTERVAL",
    "SEARCH_INDEX_SPECS",
    "SEARCH_KEY_ACTIONS",
    "SEARCH_KEY_DESCRIPTION",
    "SEARCH_KEY_INDEXES",
    "SEARCH_KEY_NAME",
    "SEARCH_KEY_UID",
    "TASK_TIMEOUT",
    "DocumentPage",
    "EventDocument",
    "EventIndex",
    "RetryPolicy",
    "SearchClient",
    "SearchDocumentError",
    "SearchError",
    "SearchIndex",
    "SearchIndexError",
    "SearchIndexSpec",
    "SearchKey",
    "SearchKeyError",
    "SearchKeySpec",
    "SearchProvisioner",
    "TaskStatus",
    "load_event_for_document",
    "reindex_events",
    "select_events_for_documents",
)
