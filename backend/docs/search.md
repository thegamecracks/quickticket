# Search

Clients search Meilisearch directly, so the backend never answers a search
query: it hands clients the instance's URL and a key that can search, and keeps
the `events` index in step with the database.

This page covers the backend's modules and the policies they own. The
end-to-end picture — the browser's query, the write path through the task
queue, the deployment topology, and the failure modes — is in
[`docs/architecture/search.md`](../../docs/architecture/search.md).

## Modules

| Module                    | Responsibility                                                       |
| ------------------------- | -------------------------------------------------------------------- |
| `search/client.py`        | `SearchClient`, the seam: retries, task waits, error translation     |
| `search/backends.py`      | `SearchBackend` protocol and the SDK adapter                         |
| `search/results.py`       | the seam's own return types                                          |
| `search/specs.py`         | the key and index specs the CLI reconciles                           |
| `search/documents.py`     | `EventDocument`, the index settings derived from it, and its loaders |
| `search/provision.py`     | `SearchProvisioner`, which reconciles the key and the indexes        |
| `search/events.py`        | `EventIndex` (sync and delete) and the `require_index` gate          |
| `search/reindex.py`       | `reindex_events`, the rebuild                                        |
| `dependencies/search.py`  | the settings, key, and indexer dependencies, and the key cache       |
| `tasks/search.py`         | `sync_event`, the task queue's write side                            |
| `routers/search.py`       | `GET /api/search/config`                                             |
| `cli.py` (`search` group) | `init-key`, `init-indexes`, and `reindex`                            |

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

Every operation QuickTicket sends to Meilisearch goes through `SearchClient`
(`src/quickticket/search/client.py`): reading and reconciling the search-only
key, provisioning indexes, and writing and pruning documents. Callers ask for
the outcome they want, not for an SDK call: a missing key or document and a
concurrent creation are return values, so no policy interprets a 404 or 409.

```mermaid
flowchart LR
    callers["callers<br/>routes, tasks, CLI"]
    policies["policies<br/>SearchProvisioner, EventIndex, reindex_events"]
    client["SearchClient<br/>retries, task waits, translation"]
    protocol["SearchBackend protocol"]
    sdk["MeilisearchBackend<br/>(meilisearch-python-sdk)"]
    fake["FakeSearchBackend<br/>(tests)"]
    meili[("Meilisearch")]

    callers --> policies --> client --> protocol
    protocol --> sdk --> meili
    protocol --> fake
```

The layers only talk downwards: a policy reads the seam's own result types
rather than SDK models, and the adapter never decides whether a failure is worth
retrying. The spec modules are the one place that builds an SDK request model,
because the adapter turns a spec into a request.

The Meilisearch calls themselves go through `SearchBackend`
(`src/quickticket/search/backends.py`), which has two adapters.
`MeilisearchBackend` is the only module that imports the SDK's errors or builds
a request through it; the tests implement the same protocol with
`FakeSearchBackend` (`tests/search/fakes.py`), so they cross the seam's
interface instead of patching the SDK's private HTTP client. The adapter maps
the outcomes an operation expects to values and raises `SearchRejected`,
`SearchUnavailable`, or `SearchInvalidResponse` for everything else; the seam
decides which of those are worth retrying.

The seam's return types live in `src/quickticket/search/results.py`:
`SearchKey`, `SearchIndex`, `TaskStatus`, and `DocumentPage`. The adapter
converts the SDK's models into them at the boundary, so a policy never imports
an SDK name to read a field, and `read_key` returns the secret value rather than
the key model.

`SearchClient` keeps what is QuickTicket's policy rather than Meilisearch's API:

- it retries a transient failure until the policy's deadline passes;
- it waits for every task an operation enqueues, so no caller reports success
  without knowing whether Meilisearch accepted the write;
- it translates what is left into `SearchError`, `SearchKeyError`,
  `SearchIndexError`, or `SearchDocumentError`. 5xx, 429, and transport
  failures are retried; 401/403 reports a master-key problem; everything else is
  permanent, including a 409 the operation did not expect, which resending
  cannot resolve.

Retrying is therefore a property of the seam, not of whether a caller
remembered to wrap itself. A call passed to the seam is a thunk, because a
failed attempt re-runs it, and it must be idempotent for the same reason: a
transient failure of the enqueue re-runs it, and Meilisearch may have applied
the request before the connection dropped. A failure while waiting retries the
wait alone, because the task already enqueued is the one being waited on.

The SDK builds its own `httpx2.AsyncClient` — it has no constructor for a client
the caller owns — so the adapter owns a connection pool. `MeilisearchBackend` is
an async context manager that proxies the SDK client's, and `SearchClient.open`
enters it, so `async with SearchClient.open(settings) as client` is the only
lifetime to manage. A client built directly over a backend does not close it:
whoever built the backend exits it.

Timeouts and retry budgets are module constants. `REQUEST_TIMEOUT` bounds each
request in `backends.py`. `RETRY_DEADLINE` in `client.py` is one operation's
whole budget: the retries, the enqueue, and the wait for the task it started
share it, so a call never blocks longer than that, and a wait that runs out of
budget is reported rather than retried. `RETRY_INTERVAL` is the sleep between
attempts, capped by what the deadline has left. A seam opened with `NO_RETRY`
makes one attempt instead, which is what the search key dependency does: it
caches a failure for a minute, so retrying inside a request would only delay
the 503. That attempt still gets the full budget, so a write that is not
retried still waits for its task.

Creating an index is the one call whose wait happens inside the SDK, so the
adapter passes the budget down as `timeout_in_ms`; without it the SDK would
poll a stalled task queue forever. A provisioning step is therefore bounded by
one budget, and `init-indexes` runs a few of them, so a dead instance takes a
few `RETRY_DEADLINE`s to report rather than one.

Three things sit over the seam. `SearchProvisioner` (`provision.py`)
reconciles the search-only key and the indexes the CLI provisions; each step is
idempotent and a concurrent provisioner's work is adopted rather than
overwritten, so a 409 means "read it again", not "fail". `EventIndex`
(`events.py`) is the task queue's write side, and `reindex_events`
(`reindex.py`) rebuilds the index. None of them knows how a request is retried
or translated.

One SDK gap: its `KeyCreate` has no `uid` field, and pydantic drops unknown
fields silently, so a key created through it would get a random UID and a new
value. `specs.py` subclasses it as `_KeyCreate` to pin `SEARCH_KEY_UID`; drop
the subclass if the SDK starts accepting `uid`. `SearchClient.create_key` takes
the `SearchKeySpec` for that reason, and the adapter builds the SDK request.

## Indexing

`quickticket search init-indexes` creates the indexes declared in
`SEARCH_INDEX_SPECS` (`src/quickticket/search/documents.py`) and applies their
settings. The settings are a `MeilisearchSettings` model rather than a raw dict,
so a misspelled attribute fails type checking instead of being ignored by
Meilisearch. Settings are applied by that command rather than by the sync tasks,
because Meilisearch reindexes a whole index whenever its searchable, filterable,
or sortable attributes change.

The adapter creates an index through `create_index(..., wait=False)` followed
by the settings update, so both the create and the reuse branch apply and wait
for the same settings task, within `RETRY_DEADLINE`. Documents are written with
the master key, since the search-only key cannot write.

Routes that change an event call `SearchIndexer.reindex_event()`. The indexer
records the event ID and queues one `sync_event(event_id)` on the request's
`TaskDispatcher` with `always()`, so the task is handed to the queue when the
request's dependency scope tears down: after the response is sent, which is
after the function-scoped session dependency has committed. The task therefore
never races the transaction that produced the change. `always()` also dispatches
for a request that rolls back, so a rolled-back entity may be re-synced; the
task re-reads the database, which makes that harmless. An unconfigured search
returns an indexer with no dispatcher, which records nothing.

`sync_event` carries only the event ID, reads the event (with its venue and
organization) when it runs, and replaces the whole document through
`SearchClient.write_documents`. Because the document is rebuilt from current
state:

- duplicate tasks are redundant writes rather than corruption, so the queue does
  not de-duplicate tasks by ID: `SearchIndexer` already collapses repeats within
  a request, and everything beyond that is the queue's to tolerate;
- out-of-order tasks still converge, so the queue does not need ordering, which
  asynctasq cannot provide anyway: `Dispatcher.dispatch` mints a fresh uuid4 per
  task and the worker runs ten tasks concurrently;
- an event whose row is gone has its document deleted, so the task is already
  safe to dispatch for deletions.

Every write path first checks that the `events` index exists, through
`require_index` (`events.py`), and refuses with "run `quickticket search
init-indexes` first" when it does not.
Meilisearch would otherwise create the index from the first document it
receives, leaving it with default settings until someone provisions it.
Existence is all the check can see: Meilisearch does not record how an index was
created, and the primary key it infers from a document matches the spec.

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
calls `require_index` before anything else, so the rebuild refuses an
unprovisioned index just like a sync task does.

The command reads every event in keyset-paginated batches of `REINDEX_BATCH_SIZE`
and waits for each batch's task before sending the next, so a failure names the
batch that caused it and the log line reports indexed, not merely enqueued,
documents. Once every document is written it pages through the index's document
IDs, `PRUNE_BATCH_SIZE` at a time, and deletes the ones whose events no longer
exist. Writing before pruning
keeps the index searchable throughout, and a run that fails partway leaves a
superset of the correct documents rather than an empty index.

The remaining race is the one the sync tasks already tolerate: a task that read
a since-deleted event can land after the prune and re-add its document until the
next rebuild.

Writes are awaited: Meilisearch accepts a document and indexes it later, so the
seam waits for the task that wrote it. A document Meilisearch rejects during
indexing (an out-of-range coordinate, say) therefore fails that task, which the
queue retries. Dispatch failures are still only logged and dropped, since the
database remains the source of truth and the next sync or rebuild repairs the
index.

Known gaps:

- Event documents embed the venue and organization display names, so renaming
  either leaves that venue's events stale until each one is next synced. Nothing
  fans a venue or organization change out to its events yet.
- Deleting an event still returns `501` and does not dispatch a sync.
- Nothing re-syncs stale events periodically.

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
  [`ADR-0006`](../../docs/adr/0006-meilisearch-for-search.md).

## Testing

Nothing in the suite needs a running Meilisearch. Provisioning, key reads, and
document writes run over `FakeSearchBackend` (`tests/search/fakes.py`), which
records the operations the seam sends and returns scripted results or failures.
`tests/search/test_backend.py` is the only suite that reaches the SDK: it fakes
the SDK's HTTP client with `search_transport_factory` to cover each adapter
operation. Cover the reconcile branches (create, reuse, patch, recreate)
whenever provisioning changes, and both the create and reuse branches of
`init-indexes`.

Route tests enable search with the `use_search` fixture and assert the
dispatched task, not the request the task would send: `tests/search/test_documents.py`
owns the document shape, and `tests/tasks/test_search.py` asserts the task
writes what the shared loader builds. `test_create_event_commits_before_search_sync`
pins the ordering between the session commit and the dispatch.

`reindex_events` is covered at its own seam in `tests/search/test_reindex.py`:
the real test database provides the events and a `FakeSearchBackend` stands in
for Meilisearch, so the test asserts the documents written and the stale document
deleted. The CLI command is covered end to end in `tests/cli/test_search.py`
with a file-backed database, which keeps the app, session, and client wiring in
the test. `tests/search/test_client.py` covers the seam itself, so the retry
and task-wait rules are asserted once rather than through each policy.
