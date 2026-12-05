# Search architecture

Search is split across three places: Meilisearch holds the index, the backend
owns the index's contents, and the browser queries Meilisearch directly. The
backend never proxies a search query, so a search costs one request from the
browser rather than two and the backend does not become a bottleneck on the
read path.

This page covers how the pieces fit together and what flows between them. The
backend's modules and their policies are in
[`backend/docs/search.md`](../../backend/docs/search.md); the frontend's wiring
and manual test script are in
[`frontend/docs/search.md`](../../frontend/docs/search.md); the decision and
its measurements are in
[ADR-0006](../adr/0006-meilisearch-for-search.md).

## Components

| Component            | Owns                                                                                               |
| -------------------- | -------------------------------------------------------------------------------------------------- |
| Meilisearch          | the `events` index, the search-only key, and the task queue that applies writes                    |
| Backend API          | `GET /api/search/config`, and dispatching a sync task for every event write                        |
| Worker               | `sync_event`, which rebuilds one document from the database                                        |
| `quickticket search` | provisioning the key and indexes, and rebuilding the index (`init-key`, `init-indexes`, `reindex`) |
| Shared cache         | the search-only key, and the marker that remembers a failed fetch                                  |
| Browser              | the InstantSearch client, which queries Meilisearch with the search-only key                       |

```mermaid
flowchart LR
    browser["Browser<br/>InstantSearch adapter"]
    api["Backend API<br/>/api/search/config"]
    db[("Database")]
    queue[("Task queue")]
    worker["Worker<br/>sync_event"]
    meili[("Meilisearch<br/>events index")]
    cache[("Shared cache")]
    cli["quickticket search<br/>init-key / init-indexes / reindex"]

    browser -->|"GET config"| api
    api -->|"event writes"| db
    api -->|"dispatch sync_event(event_id)"| queue
    queue --> worker
    worker -->|"re-read the event"| db
    api -->|"read the search key<br/>(cached for a minute)"| cache
    cache -.->|"cache miss: read key"| meili
    browser ==>|"POST /multi-search<br/>search-only key"| meili
    worker ==>|"replace the document<br/>master key"| meili
    cli ==>|"reconcile key and indexes"| meili
    cli -.->|"read events on reindex"| db
```

The thick arrows are the two paths a user notices: the browser's query, and the
write that makes a new event searchable. Everything else is provisioning or
bookkeeping.

## Read path: config, then a direct query

The browser cannot be configured with Meilisearch's master key, and Meilisearch
derives a key's value from that master key, so the backend hands out the
search-only key at request time. The key is identical for every worker, so it
is read through the shared cache rather than on every request.

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as Backend API
    participant C as Shared cache
    participant M as Meilisearch

    B->>A: GET /api/search/config
    A->>C: read the key (scoped to the URL)
    alt cached
        C-->>A: key
    else cache miss
        A->>M: read it by UID (master key, no retries)
        M-->>A: key
        A->>C: store it for a minute
        Note over A,C: a failure is stored as a marker instead
    end
    A-->>B: 200 {url: public_url, api_key}
    B->>M: POST /multi-search (index=events)
    M-->>B: hits
```

Three details follow from this shape:

- The URL in the response is `public_url`, not the backend's `url`. The
  backend's URL is often a cluster-internal name the browser cannot resolve, so
  a deployment has to publish a URL browsers can reach and allow the browser's
  origin (Meilisearch always answers with `Access-Control-Allow-Origin: *`).
- The response is `Cache-Control: no-store`. The key rotates with the master
  key, and a cached copy in the browser would outlive the rotation.
- Only two failures are visible here: `501 Search is not configured (.env)`
  when `settings.search` is unset, and `503 Search is unavailable` when the key
  cannot be read. The 503 is also cached for a minute, so a down instance is
  probed once per minute rather than once per request.

The route is public, like the events listing: the key it hands out can only
search, and Meilisearch has no per-key limits, so there is nothing to
authenticate. That is also why the key can be shared with every visitor.

The browser then talks to Meilisearch on its own. `@meilisearch/instant-meilisearch`
translates InstantSearch's parameters into `multi-search` requests, which is why
the network panel shows `indexUid: "events"` and a `limit` one greater than the
page size: the extra hit tells the adapter whether another page exists.

## Write path: an event change reaches the index

The index is derived state. Nothing writes to it except a task that re-reads
the database, so the write path is "record the ID, dispatch after the
transaction, rebuild the document from current state".

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as Backend API
    participant D as Database
    participant Q as Task queue
    participant W as Worker
    participant M as Meilisearch

    B->>A: POST /api/events or PATCH /api/events/{id}
    A->>D: write the event
    A->>A: indexer.reindex_event(event)
    A->>D: commit (session dependency teardown)
    A-->>B: 201 or 200
    Note over A: request teardown, after the response is sent
    A->>Q: dispatch sync_event(event_id)
    Q->>W: sync_event(event_id)
    W->>D: re-read the event, its venue, and its organization
    W->>M: require_index, then replace the document
    M-->>W: task result (the seam waits for it)
```

The ordering is the whole point of the indexer dependency:

- `SearchIndexer` is request-scoped, so its teardown runs after the response is
  sent, which is after the function-scoped session has committed. A task
  dispatched inline would race the transaction and could read the old row.
- Only IDs cross the queue. The task re-reads the event with the eager-load
  chain the document needs, so no ORM state is serialized and no task has to
  trust a stale snapshot.
- The document is replaced whole. A duplicate, late, or reordered task
  therefore converges on the current row instead of appending or patching.
  That is what lets the queue skip de-duplication and ordering.
- An event whose row is gone has its document deleted by the same task, so the
  task is already correct for deletions even though the delete route is not
  implemented yet.
- A dispatch failure is logged and dropped: the database is the source of
  truth, and the next sync or rebuild repairs the index.

`sync_event` runs on the `low-priority` queue, so indexing does not take
priority over a ticket receipt or another user-facing task. It refuses to write
when the `events` index is missing (`require_index`), because Meilisearch would
otherwise create the index from the first document and leave it with default
settings.

## Rebuild path

A rebuild is the same write repeated for every row, followed by a prune. It
exists because a direct database import bypasses the routes that dispatch
syncs, and because an index can drift when tasks fail.

```mermaid
flowchart LR
    start([quickticket search reindex]) --> gate{"events index provisioned?"}
    gate -- "no" --> refuse["fail: run init-indexes first"]
    gate -- "yes" --> read["read the next 1000 events by id"]
    read --> write["build their documents, write the batch,<br/>wait for Meilisearch's task"]
    write --> more{"any events left?"}
    more -- "yes" --> read
    more -- "no" --> scan["page through the index's document IDs"]
    scan --> prune["delete the documents whose events are gone"]
    prune --> finish([done: indexed and pruned counts logged])
```

Writing before pruning keeps the index searchable for the whole run, and a run
that fails partway leaves a superset of the correct documents rather than an
empty index. The remaining race is a sync task that read a since-deleted event
and lands after the prune, which the next rebuild repairs.

## Provisioning path

Provisioning is two reconcilers, both idempotent and both run by the CLI. A
deployment outside compose runs them once per instance, and compose's
`search-init` service runs them on every `docker compose up`.

```mermaid
flowchart TD
    find["find the key by UID"] --> match{"exists and<br/>permissions match?"}
    match -- "yes" --> patch["patch name and description"]
    match -- "no" --> recreate["delete the stale key"]
    recreate --> create["create the key with the fixed UID"]
    create --> adopted{"created?"}
    adopted -- "no (409)" --> find
    adopted -- "yes" --> ready([value derived from UID and master key])
    patch --> ready
```

The key is reconciled rather than configured because Meilisearch generates its
value from the UID and the master key, and refuses to change its permissions
after creation. Reusing the UID is what keeps the value stable across restarts
and identical for every worker.

```mermaid
flowchart TD
    find["find the index by uid"] --> exists{"exists?"}
    exists -- "no" --> create["create it with the spec's primary key"]
    exists -- "yes" --> adopt["adopt the existing index"]
    create --> settings["apply the spec's settings,<br/>waited for within the retry budget"]
    adopt --> settings
    settings --> ready([index is provisioned and searchable])
```

Settings are applied by the command rather than by the sync tasks, because
Meilisearch reindexes an entire index whenever its searchable, filterable, or
sortable attributes change. Applying them on every write would turn each event
change into a full reindex.

## Consistency model

| Property                          | How it holds                                                                                |
| --------------------------------- | ------------------------------------------------------------------------------------------- |
| The database is authoritative     | Every document is rebuilt from a row; the index is never edited by hand or patched          |
| Writes are idempotent             | A whole-document replace converges regardless of duplicates or order                        |
| A write is acknowledged, not lost | The seam waits for Meilisearch's task, so a rejected document fails the task and is retried |
| Writes target a provisioned index | `require_index` refuses a write when the `events` index is missing                          |
| A rebuild is safe to interrupt    | Documents are written before stale ones are pruned                                          |
| A query is never proxied          | The backend's read-side surface is the config route only                                    |

Known gaps, in addition to those listed in the backend guide:

- Renaming a venue or organization leaves its events' embedded names stale
  until each event is next synced; nothing fans a rename out to its events.
- `DELETE /api/events/{id}` still returns `501`, so a deleted event stays
  searchable until a rebuild prunes it.
- Nothing re-syncs the index periodically, so a dropped dispatch or a failed
  task leaves the index behind until someone runs `search reindex`.
- The `venues` and `organizations` indexes are in the search-only key's scope
  but are neither provisioned nor filled. A query against either fails with
  `index_not_found`.
- The Kubernetes manifests ship Meilisearch and the worker's search settings,
  but no `search-init` job, so provisioning there is manual. `worker-dev.yaml`
  also omits `BACKEND__SEARCH__PUBLIC_URL`, which `SearchSettings` requires, so
  the worker fails settings validation as written.

## Failure modes

| What you see                                          | What it means                                                       | What to do                                                           |
| ----------------------------------------------------- | ------------------------------------------------------------------- | -------------------------------------------------------------------- |
| `501 Search is not configured (.env)` from the config | `settings.search` is unset                                          | set the three `BACKEND__SEARCH__*` variables                         |
| `503 Search is unavailable` from the config           | the key could not be read, or the master key is rejected            | check the instance and master key; the failure clears after a minute |
| Search UI replaced by the REST list, no notice        | the config never loaded                                             | fix the backend's search settings                                    |
| "Event searching is offline…" over the REST list      | the config loaded but `multi-search` never reached Meilisearch      | start Meilisearch and press "Try again"                              |
| `Search failed: … events not found`                   | the index is missing                                                | run `search init-indexes`, then `search reindex`                     |
| A task fails with "run `search init-indexes` first"   | a write reached an unprovisioned index                              | run `search init-indexes`                                            |
| New events do not appear in search                    | the dispatch or the task failed, or the rows were inserted directly | run `search reindex` and check the worker's logs                     |

## Deployment topology

Compose runs Meilisearch as a service next to the backend, and provisions it
with a one-shot service before anything that needs it starts:

| Service       | Role                                                                  |
| ------------- | --------------------------------------------------------------------- |
| `search`      | Meilisearch, publishing `127.0.0.1:7700` so the browser can reach it  |
| `search-init` | `search init-key && search init-indexes`, re-run on every `up`        |
| `backend`     | API; waits for `search-init` to complete successfully                 |
| `worker`      | task consumer; waits for `search-init` too, since it writes documents |
| `cache`       | Redis, holding both the search key cache and the task queue           |

`MEILI_ENV=production` rejects a master key shorter than 16 bytes, which is why
`BACKEND__SEARCH__MASTER_API_KEY` validates the same length. Rotating the master
key invalidates every derived key, so the search-only key is re-derived on the
next read, within a minute.

The Kubernetes manifests follow the same split: `meilisearch-dev.yaml` runs the
instance with a PVC and an `IngressRoute` at `search-dev-qt.aerosol.dev`, and
`worker-dev.yaml` consumes tasks with the in-cluster URL
`http://quickticket-meilisearch-dev.quickticket.svc.cluster.local:7700` and the
master key from `quickticket-secret-dev`. The browser's `public_url` has to be
a URL that reaches the same instance from outside the cluster.

Meilisearch keeps its index in mmap'd files, so a container's memory reading
after a restart understates what indexing needs. Size limits from the indexing
peak, not the idle number; see
[ADR-0006](../adr/0006-meilisearch-for-search.md).
