# Search

Clients search Meilisearch directly, so the backend's job is only to hand them
its URL and a key that can search. That key model is the part worth knowing
before touching `src/quickticket/search.py` or `routers/search.py`.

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

Nothing in `src/` creates or fills the `events`, `venues`, or `organizations`
indexes yet, and the search-only key cannot write to them. The worker task that
syncs an event, venue, or organization on create/update/delete, and a command to
rebuild the indexes, are still TODO; until then the config route hands out a
key for indexes that do not exist.

A missing key, an unreachable instance, or a rejected master key all surface as
`503 Search is unavailable` from `/api/search/config`, because search being
down is not a broken config.

## Deployment notes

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

Provisioning and key reads are tested against `httpx2.MockTransport`, and the
config route against an overridden `get_http_client`; nothing in the suite needs
a running Meilisearch. Cover the reconcile branches (create, reuse, patch,
recreate) whenever provisioning changes.
