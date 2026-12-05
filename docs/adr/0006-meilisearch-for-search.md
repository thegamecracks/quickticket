# Meilisearch for search

QuickTicket searches events, venues, and organizations through a dedicated
search engine rather than the database. Meilisearch replaces the Typesense
integration this branch started with, because it is lighter where it matters
for a dev-machine-first deployment: a 2.9x smaller image, half the idle memory,
and sub-second starts and restarts. That is not a pure win, which is why the
numbers are recorded here.

|                            | Typesense 30.2 | Meilisearch v1.59.0 |
| -------------------------- | -------------- | ------------------- |
| Image                      | 1.42 GB        | 491 MB              |
| Idle, empty                | 62 MiB         | 32.5 MiB            |
| Start → healthy            | 3.3s           | 0.7s                |
| Index 20k documents        | 1.4s           | 1.8s                |
| Memory after indexing      | 154 MiB        | 163 MiB             |
| Peak memory while indexing | 359 MiB        | 575 MiB             |
| Index on disk              | 55 MB          | 70 MB               |
| Restart → healthy          | 3.1s           | 73ms                |

Measured on one host with default tuning, using 20,000 events (18 MB of JSON)
indexed the same way into both engines.

## Considered Options

**Typesense** indexes faster and uses less memory once the index is loaded. It
lost on the cost paid on every start and restart, and on image size.

**PostgreSQL full-text search** needs no extra service, but ranking, typo
tolerance, and faceting would all be ours to build and tune.

## Consequences

- Meilisearch keeps its index in mmap'd files, so a container's memory reading
  drops to ~33 MiB after a restart while the host page cache holds the index.
  Sizing a memory limit from the post-restart number under-provisions the
  indexing peak.
- Meilisearch generates API key values from its master key, so the backend
  cannot be configured with a search key; it reads the value from the instance
  with a fixed key UID.
- Meilisearch applies writes as tasks, so a document it rejects is only
  reported by that task. The backend's request seam waits for every task it
  enqueues rather than treating an accepted write as a successful one.
- The SDK sits behind a `SearchBackend` protocol
  (`backend/src/quickticket/search/_backends.py`). `MeilisearchBackend` is the
  only module that imports its errors or builds a request through it, and the
  tests implement the same protocol with a fake, so the seam's interface is
  QuickTicket's rather than the SDK's. The SDK still supplies the transport and
  the response models, which the adapter converts into the seam's own types
  (`backend/src/quickticket/search/results.py`).
- Rotating the master key invalidates every derived key, including the
  search-only key, which is re-derived automatically on the next read.
