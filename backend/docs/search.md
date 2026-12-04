# Search

Clients search Meilisearch directly, so the backend never answers a search
query: it hands clients the instance's URL and a key that can search, and keeps
the `events` index in step with the database.

## API keys

Meilisearch generates a key's value from the key's UID and the master key, so
the value cannot be chosen or configured. QuickTicket therefore owns a key with
a fixed UID (`SEARCH_KEY_UID`) and reads its value back with the master key.
Every worker derives the same value, so the key is cached in the shared cache
for a minute: one fetch serves the whole deployment. The cached key is scoped
to the Meilisearch URL it was read from, so deployments that share a cache
never hand out each other's key. Clients can share the key freely: it is a
bearer token, not a session, with no per-key limits.

`quickticket search init-key` reconciles that key. Meilisearch refuses to change
a key's actions or indexes after creation, so the command reuses a key whose
permissions match, deletes and recreates one that does not, and only patches
name and description in place. The backend never writes keys; it only reads the
one the command provisioned.

Nothing in `src/` fills the `venues` or `organizations` indexes yet, and the
search-only key cannot write to any of them. The worker task that syncs a venue
or organization on create/update/delete is still TODO.

## Client

Every request to Meilisearch goes through `SearchClient`, a thin wrapper over
the `meilisearch-python-sdk` client. That client attaches the master key
itself, so callers never handle the secret or pass a URL around.

The SDK builds its own `httpx2.AsyncClient` — it has no constructor for a client
the caller owns — so every `SearchClient` owns a connection pool and must be
closed. Build one with `SearchClient.from_settings()`, which applies
`CLIENT_TIMEOUT`, and let the context manager close it; that is why the request
dependency and the task queue no longer take `HTTPClientDep`.

The SDK supplies the transport, the response models, and the key and index
routes. `SearchClient` keeps what is QuickTicket's policy rather than
Meilisearch's API: the reconcile branches, the retry loop, and the error
taxonomy. The SDK raises `MeilisearchApiError`, `MeilisearchCommunicationError`,
or `MeilisearchTimeoutError`; `_call` translates them into
`SearchError`/`SearchKeyError`/`SearchIndexError`, retrying 5xx, 409, and
transport failures, and reporting 401/403 as a master-key problem.

One SDK gap: its `KeyCreate` has no `uid` field, and pydantic drops unknown
fields silently, so a key created through it would get a random UID and a new
value. `specs.py` subclasses it as `_KeyCreate` to pin `SEARCH_KEY_UID`; drop
the subclass if the SDK starts accepting `uid`.

## Indexing

`quickticket search init-indexes` creates the indexes declared in
`SEARCH_INDEX_SPECS` (`src/quickticket/search/documents.py`) and applies their
settings. The settings are a `MeilisearchSettings` model rather than a raw dict,
so a misspelled attribute fails type checking instead of being ignored by
Meilisearch. Settings are applied by that command rather than by the sync tasks,
because Meilisearch reindexes a whole index whenever its searchable, filterable,
or sortable attributes change.

Creating an index goes through `create_index(..., wait=True)`, so the command
returns only after Meilisearch has created the index and applied its settings,
within `PROVISION_TASK_TIMEOUT_MS`. An index that already exists has its
settings patched without waiting for the resulting task, as before. Documents
are written with the master key, since the search-only key cannot write.

Routes that change an event call `SearchIndexer.reindex_event()`. The indexer is
a request-scoped dependency, so its teardown runs after the response is sent,
which is after the function-scoped session dependency has committed. The task
therefore never races the transaction that produced the change. Teardown also
runs for a request that rolls back, so a rolled-back entity may be re-synced;
the task re-reads the database, which makes that harmless.

`sync_event` carries only the event ID, reads the event (with its venue and
organization) when it runs, and replaces the whole document with
`POST /indexes/events/documents`. Because the document is rebuilt from current
state:

- duplicate tasks are redundant writes rather than corruption, so the queue does
  not de-duplicate tasks by ID: `SearchIndexer` already collapses repeats within
  a request, and everything beyond that is the queue's to tolerate;
- out-of-order tasks still converge, so the queue does not need ordering, which
  asynctasq cannot provide anyway: `Dispatcher.dispatch` mints a fresh uuid4 per
  task and the worker runs ten tasks concurrently;
- an event whose row is gone has its document deleted, so the task is already
  safe to dispatch for deletions.

The remaining race is a task that reads, stalls, and then writes landing after a
task that read newer state. The window is one task's preemption between its read
and its write.

### The event document

`EventDocument` (`src/quickticket/search/documents.py`) is the one declaration
of what the `events` index stores. A field marked `SEARCHABLE`, `FILTERABLE`, or
`SORTABLE` contributes its path to the index settings, and the field marked
`PRIMARY_KEY` becomes the index's primary key, so `EVENTS_INDEX_SPEC` cannot
drift from the document: adding an attribute to the document declares how
Meilisearch may use it in the same line. Nested documents contribute dotted
paths (`venue.display_name`, `ticket_price.amount`), and the `geo` field is
serialized under Meilisearch's reserved `_geo` attribute, omitted entirely when
the venue has no coordinates. Timestamps are UNIX epoch seconds because that is
what Meilisearch sorts and filters.

`EventDocument.from_event()` builds the document from an event, and
`to_index_document()` serializes it to the JSON that is written. The event's
venue and organization are embedded, so the eager-load chain lives next to the
fields that read it: `load_event_for_document()` and
`select_events_for_documents()` are the only supported ways to read events for a
document, and callers cannot forget the relationships.

### Rebuilding the events index

`quickticket search reindex` rebuilds the `events` index from the database. It
refuses to run when the index does not exist, because Meilisearch would
otherwise create it from the first document it receives with default settings;
run `search init-indexes` first.

The command reads every event in keyset-paginated batches of `REINDEX_BATCH_SIZE`
and waits for each batch's task before sending the next, so a failure names the
batch that caused it and the log line reports indexed, not merely enqueued,
documents. Once every document is written it pages through the index's document
IDs and deletes the ones whose events no longer exist. Writing before pruning
keeps the index searchable throughout, and a run that fails partway leaves a
superset of the correct documents rather than an empty index.

The remaining race is the one the sync tasks already tolerate: a task that read
a since-deleted event can land after the prune and re-add its document until the
next rebuild.

Known gaps:

- Event documents embed the venue and organization display names, so renaming
  either leaves that venue's events stale until each one is next synced. Nothing
  fans a venue or organization change out to its events yet.
- Deleting an event still returns `501` and does not dispatch a sync.
- Nothing re-syncs stale events periodically.
- Writes are not awaited. Meilisearch accepts a document and indexes it later,
  so a document that fails during indexing (an out-of-range coordinate, say) is
  only visible in Meilisearch's task list. Queue failures are retried by the
  task queue; dispatch failures are logged and dropped, since the database
  remains the source of truth. `search reindex` is the exception: it waits for
  every task and fails on a rejected document.

A missing key, an unreachable instance, or a rejected master key all surface as
`503 Search is unavailable` from `/api/search/config`, because search being
down is not a broken config. The failure is cached under the same key for a
minute, so a down instance is probed once per minute rather than once per
request, and recovers on its own once the marker expires.

## Deployment notes

- Compose's `search-init` service runs `search init-key` and `search
  init-indexes` on every `docker compose up`; a deployment outside compose must
  run both once per instance. Without `init-indexes`, Meilisearch creates the
  index from the first document it receives and the filterable, sortable, and
  searchable attributes are left at their defaults. Run `search reindex` once
  after importing events directly into the database, or whenever the index is
  suspected of drifting.
- `MEILI_ENV=production` rejects a master key shorter than 16 bytes, which is
  why `BACKEND__SEARCH__MASTER_API_KEY` validates the same length.
- Rotating the master key invalidates every derived key. Re-run `search init-key`
  if the new key's permissions or metadata should differ; otherwise the next
  config read picks up the new value once the cached key expires, within a
  minute.
- Meilisearch always answers with `Access-Control-Allow-Origin: *`. The search
  key is the only gate, so keep it scoped to the `search` action.
- Container memory readings after a restart are misleading: the index lives in
  mmap'd files charged to the host page cache, not to the container. See
  [`docs/adr/0005-meilisearch-for-search.md`](../../docs/adr/0005-meilisearch-for-search.md).

## Testing

Provisioning, key reads, and document writes are tested against
`httpx2.MockTransport`; nothing in the suite needs a running Meilisearch. The
SDK constructs its own HTTP client, so tests replace the class it constructs:
`tests/conftest.py` exposes `mock_search_transport` (a handler installer behind
`use_search`) and `search_transport_factory` (for tests that build a client
directly). Cover the reconcile branches (create, reuse, patch, recreate)
whenever provisioning changes, and both the create and reuse branches of
`init-indexes`.

Route tests enable search with the `use_search` fixture and assert the
dispatched task, not the request the task would send: `tests/search/test_documents.py`
owns the document shape, and `tests/tasks/test_search.py` asserts the task
writes what the shared loader builds. `test_create_event_commits_before_search_sync`
pins the ordering between the session commit and the dispatch.

`reindex_events` is covered at its own seam in `tests/search/test_client.py`:
the real test database provides the events and a `MockTransport` stands in for
Meilisearch, so the test asserts the documents written and the stale document
deleted. The CLI command is covered end to end in `tests/cli/test_search.py`
with a file-backed database, which keeps the app, session, and client wiring in
the test.
