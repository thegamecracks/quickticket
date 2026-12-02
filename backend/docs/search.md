# Search

Clients search Meilisearch directly, so the backend never answers a search
query: it hands clients the instance's URL and a key that can search, and keeps
the `events` index in step with the database.

## API keys

Meilisearch generates a key's value from the key's UID and the master key, so
the value cannot be chosen or configured. QuickTicket therefore owns a key with
a fixed UID (`SEARCH_KEY_UID`), reads its value back with the master key, and
caches it in process for a minute. Every worker derives the same value, and
clients can share it freely: it is a bearer token, not a session, with no
per-key limits.

`quickticket search init-key` reconciles that key. Meilisearch refuses to change
a key's actions or indexes after creation, so the command reuses a key whose
permissions match, deletes and recreates one that does not, and only patches
name and description in place. The backend never writes keys; it only reads the
one the command provisioned.

Nothing in `src/` fills the `venues` or `organizations` indexes yet, and the
search-only key cannot write to any of them. The worker task that syncs a venue
or organization on create/update/delete, and a command to rebuild an index from
the database, are still TODO.

## Client

Every request to Meilisearch goes through `SearchClient`, which attaches the
master key itself, so callers never handle the secret or pass a URL around. The
two constructors differ only in who closes the HTTP client:
`SearchClient.from_settings()` owns one and applies `CLIENT_TIMEOUT`, which the
CLI needs, while the plain constructor wraps a client the caller owns — the
request dependency and the task queue reuse the app's shared HTTP client.

## Indexing

`quickticket search init-indexes` creates the indexes declared in
`SEARCH_INDEX_SPECS` (`src/quickticket/search.py`) and applies their settings.
Settings are applied by that command rather than by the sync tasks, because
Meilisearch reindexes a whole index whenever its searchable, filterable, or
sortable attributes change. Documents are written with the master key, since the
search-only key cannot write.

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

Known gaps:

- Event documents embed the venue and organization display names, so renaming
  either leaves that venue's events stale until each one is next synced. Nothing
  fans a venue or organization change out to its events yet.
- Deleting an event still returns `501` and does not dispatch a sync.
- Nothing re-syncs stale events periodically or rebuilds an index from the
  database.
- Writes are not awaited. Meilisearch accepts a document and indexes it later,
  so a document that fails during indexing (an out-of-range coordinate, say) is
  only visible in Meilisearch's task list. Queue failures are retried by the
  task queue; dispatch failures are logged and dropped, since the database
  remains the source of truth.

A missing key, an unreachable instance, or a rejected master key all surface as
`503 Search is unavailable` from `/api/search/config`, because search being
down is not a broken config.

## Deployment notes

- Compose's `search-init` service runs `search init-key` and `search
  init-indexes` on every `docker compose up`; a deployment outside compose must
  run both once per instance. Without `init-indexes`, Meilisearch creates the
  index from the first document it receives and the filterable, sortable, and
  searchable attributes are left at their defaults.
- `MEILI_ENV=production` rejects a master key shorter than 16 bytes, which is
  why `BACKEND__SEARCH__MASTER_API_KEY` validates the same length.
- Rotating the master key invalidates every derived key. Re-run `search init-key`
  if the new key's permissions or metadata should differ; otherwise the next
  config read picks up the new value.
- Meilisearch always answers with `Access-Control-Allow-Origin: *`. The search
  key is the only gate, so keep it scoped to the `search` action.
- Container memory readings after a restart are misleading: the index lives in
  mmap'd files charged to the host page cache, not to the container. See
  [`docs/adr/0001-meilisearch-for-search.md`](../../../docs/adr/0001-meilisearch-for-search.md).

## Testing

Provisioning, key reads, and document writes are tested against
`httpx2.MockTransport`; nothing in the suite needs a running Meilisearch. Cover
the reconcile branches (create, reuse, patch, recreate) whenever provisioning
changes, and both the create and reuse branches of `init-indexes`.

Route tests enable search with the `use_search` fixture and assert the
dispatched task, not the request the task would send: `tests/tasks/test_search.py`
owns the document shape. `test_create_event_commits_before_search_sync` pins
the ordering between the session commit and the dispatch.
