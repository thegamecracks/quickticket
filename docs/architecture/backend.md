# Backend architecture

This document records contracts that span modules: how a request is assembled,
where transactions begin and end, how authentication crosses the cache and
database, and which invariants the worker and image pipeline depend on.
Rationale for a single module stays in that module's docstrings, and test seams
stay in [`backend/docs/testing.md`](../../backend/docs/testing.md).

Search spans the browser, the API, the worker, the CLI, and a separate service,
so its end-to-end architecture lives in [`search.md`](search.md) rather than
here; the section below records only the contracts the rest of the backend
depends on.

Architectural decisions with meaningful trade-offs are recorded in
[`docs/adr/`](../adr/).

## Composition root

`quickticket.app.app()` loads `Settings`, configures logging, and delegates to
`create_app_from_settings()`. Tests call the factory directly because logging is
not part of the behavior under test.

The ASGI lifespan creates the shared `AsyncExitStack` and the asynctasq
integration. Long-lived resources are created lazily by dependencies, cached on
`app.state`, and closed by pushing cleanup onto that stack:

| State             | Created by            | Lifetime                          |
| ----------------- | --------------------- | --------------------------------- |
| `settings`        | `get_settings`        | App process                       |
| `engine`          | `AsyncEngineFactory`  | App process, disposed on shutdown |
| `cache`           | `get_cache`           | App process                       |
| `store`           | `get_object_store`    | App process                       |
| `limits_storage`  | `get_limits_storage`  | App process                       |
| `limits_strategy` | `get_limits_strategy` | App process                       |
| `stripe_service`  | `get_stripe_service`  | App process, lazily on first use  |
| `token_refresher` | `get_token_refresher` | App process                       |
| `stack`           | `lifespan`            | App process                       |

This is why dependencies first check `app.state` before constructing anything:
several dependencies are resolved on every request, but their backends must not
be recreated per request. It is also why a new resource with cleanup belongs on
the exit stack rather than in a module-level singleton.

The app-level dependencies `apply_request_limit` and `store_response_object`
run for every API route. Rate limiting resolves `OptionalUserDep`, so
authentication, including token refresh, happens before a route or the rate
limit itself runs.

## Request and response pipeline

Middleware is added in LIFO order: the last `add_middleware()` call is the
outermost layer and sees the request first. The effective order is:

| Layer, outermost first    | Purpose                                                                  |
| ------------------------- | ------------------------------------------------------------------------ |
| `CSRFMiddleware`          | Double-submit check, when `csrf_secret` is configured                    |
| `SecureCookiesMiddleware` | Encrypts outgoing cookies and decrypts incoming ones                     |
| `SessionMiddleware`       | Signs the session cookie                                                 |
| `preserve_headers`        | Transfers headers from FastAPI's temporary response to the real response |
| profiling middleware      | Optional `?profile=1` HTML response                                      |
| `TrustedHostMiddleware`   | Rejects unexpected `Host` headers                                        |
| `ProxyHeadersMiddleware`  | Applies trusted `X-Forwarded-*` headers                                  |
| `GZipMiddleware`          | Compresses responses                                                     |
| `CORSMiddleware`          | Adds CORS headers to responses that reach it                             |

The order is not cosmetic:

- CSRF must sit outside `SecureCookiesMiddleware`. The secure-cookies library
  drops cookies it does not process from the incoming `Cookie` header, including
  the `csrftoken` it is told to exclude, so an inner CSRF middleware would never
  see its token. The CSRF token is signed rather than encrypted, which is why
  running the check outside encryption is acceptable.
- `SecureCookiesMiddleware` must sit outside `SessionMiddleware` so it sees the
  session cookie after the session layer writes it. `csrftoken` is excluded from
  encryption because the frontend must read it.
- `preserve_headers` sits outside profiling but inside the session and cookie
  layers. It must see responses produced by inner middleware and exception
  handlers, but it must run before the session cookie is serialized and before
  cookies are encrypted. It appends headers rather than replacing them because
  `Set-Cookie` is multi-valued.
- The session and `CookieSession` dependencies are function-scoped. A
  function-scoped dependency's teardown runs before response serialization, so
  `get_async_session` commits and `get_cookie_session` writes the session back
  before the response is finalized.

FastAPI creates a temporary response object for dependencies. If a route raises
or returns its own `Response`, that object is discarded. `store_response_object`
stashes it on `request.state.temp_response`, and `preserve_headers` merges its
headers into whatever response actually reaches the ASGI server. This is how
rate-limit headers and cookies set by dependencies survive redirects and error
handlers. A new middleware that returns its own response and must preserve those
headers has to be added inside `preserve_headers` (before it in the factory).

`ForcedResponse` is the supported way for a dependency to interrupt the request
and return a response, typically a redirect. The exception handler returns the
attached response; `preserve_headers` still merges the temporary response's
headers into it.

Error-to-status mapping is also cross-module:

- `EntityNotFound` becomes 400 by default.
- `ORMEntityNotFound` becomes 404 when all of its identifiers appear in the URL
  path, and 400 otherwise. This lets `/venues/{id}` return 404 for a
  well-formed-but-missing ID while a body reference to a missing entity returns
  400. The check is a path heuristic and does not inspect query parameters.
- `UnauthorizedError` becomes 403. Missing authentication is a separate 401 from
  `get_user_or_fail`.
- File-processing errors become 400, except animation/format/unidentified-image
  errors, which become 415. Pillow's decompression-bomb error becomes 400.

## Transactions and session lifetime

`AsyncEngineFactory` caches one engine per app and disposes it on shutdown. For
SQLite it installs a connection factory that enables foreign keys and WAL mode.
`PRAGMA foreign_keys` is a no-op inside a transaction, so the factory briefly
enables autocommit to run it, then restores the previous autocommit setting.
This is what makes SQLite enforce the same `ON DELETE` behavior as PostgreSQL.

`get_async_sessionmaker` yields a per-request sessionmaker with
`expire_on_commit=False`. On SQLite it binds the sessionmaker to a request-scoped
connection with `join_transaction_mode="create_savepoint"`, so nested sessions
(notably `ImageService` and the test suite) nest via a savepoint instead of
opening a second writer. Concurrent requests still open separate connections and
can contend for SQLite's single writer. On other dialects the sessionmaker binds
to the engine, so nested sessions receive independent connections and
transactions.

`get_async_session` wraps the request in `make_session.begin()`. A normal exit
commits; an exception rolls back. `ForcedResponse` is the exception: it commits
before re-raising, because a dependency that redirects has usually already
written state (for example, registration tokens) and the redirect is the
intended successful outcome. A plain `HTTPException` still rolls back.

This creates two deliberate early-commit points:

- `RegistrationController.persist_tokens` writes an identity's token fields in a
  separate session after a successful refresh or a failed-refresh token clear.
  Refreshes may rotate the refresh token, and a later request failure must not
  roll the new tokens back. On SQLite the separate session reuses the request
  connection with a savepoint; on other dialects it gets its own connection.
- `ImageService` opens its own session to commit the `StorageObject` row before
  the request finishes, so a later route failure does not remove the database
  record for an object already written to storage.

On SQLite, "use a second session" still shares the request connection, so its
commit is a savepoint release and remains tied to the request transaction. On
PostgreSQL, the second session gets its own connection and commits
independently.

## Caching external resources

Three values are shared between workers instead of being fetched by each
request: the search-only key, the OpenID provider's discovery document, and its
signing keys. The search key's cache entry is what keeps
`GET /api/search/config` from calling Meilisearch on every request.
`quickticket.cache.cached_fetch` owns that cache-aside policy — reading the
cache, the `ERROR: ` marker protocol, the success and failure TTLs, and the
status and detail a client sees — so a resource only supplies how to fetch its
text and how to parse it.

Cache keys are scoped to the resource they came from: the search key to the
Meilisearch URL, provider metadata to the discovery URL, so two deployments
sharing a cache cannot hand out each other's values. Successes live for one
minute (search key) or one hour (provider metadata). A failed fetch or parse is
remembered for one minute as a marker, so a down or misconfigured resource is
probed once per minute rather than on every request, and recovers when the
marker expires. The marker is logged, never returned to the client.

The single-use `oauth-state-{state}` entry used by the login flow is a
different pattern: it is written and popped by one flow, not shared across
requests.

## Authentication and session model

QuickTicket uses a backend-for-frontend session:

- The browser holds one signed and encrypted session cookie containing
  `user_id` and `login_at`. It does not hold access or refresh tokens.
- The access, refresh, and ID tokens live on the `OpenIDIdentity` row.
- The session cookie is trusted for the user's identity, but not for
  authentication. Every request validates the stored access token against the
  provider; if it is expired or invalid, the backend refreshes it. If refresh
  fails, the tokens and login are cleared and required routes return 401.

`get_or_refresh_identity` is the single place that turns the session cookie into
an identity and token pair. It currently selects one identity per user, ordered
by issuer, so linking multiple OpenID providers is possible in the schema but
not supported by request resolution yet.

`TokenRefresher` serializes identity resolution per user with an in-process
`anyio.Lock`, so two requests cannot refresh the same token concurrently. The
lock is keyed by user ID because the identity's `(issuer, sub)` is not known
until after the lookup; this serializes every identity a user has, which is
equivalent while one identity per user is supported. Locks are per-process, so
multiple webserver processes can still race to refresh the same token. Fixing
that needs sticky sessions or a queue.

Registration first matches an identity by `(issuer, sub)`, then by a verified
email claim, then creates a new user. The email path assumes the provider's
verified email identifies the same person; the database still enforces unique
user emails. A new user is flushed and refreshed so the session cookie can carry
its generated ID.

The login flow is split across the cache, cookies, and provider:

1. `POST /api/auth/login` generates a PKCE verifier, nonce, and state. It stores
   the verifier in the shared cache under `oauth-state-{state}` and sets nonce,
   state, and post-redirect cookies scoped to the auth route's path.
2. `GET /api/auth/post-login` checks the state query against the state cookie,
   pops the verifier from the cache (single use), exchanges the code, validates
   the access and ID tokens, checks the ID token's nonce against the nonce
   cookie, registers the user, and clears the flow cookies.
3. The redirect URI is restricted to the glob patterns in
   `settings.frontend.redirect_uris`. The post-login redirect is stored in a
   cookie and validated again, so an attacker cannot change it between the two
   requests. CORS origins are derived from the same redirect patterns.

Provider discovery and JWKS responses are cached through
[`cached_fetch`](#caching-external-resources), which scopes them to the
discovery URL and remembers failures so an unreachable or misconfigured provider
is probed once per minute.

The provider contract is stricter than "any OpenID provider":

- Access tokens must be JWTs, because the backend validates them locally rather
  than calling the provider's introspection endpoint.
- The access-token registry requires issuer, audience, `azp`, `typ`, `exp`,
  `iat`, and `sub`.
- The ID-token registry requires the profile claims used during registration
  (`email`, `name`, `given_name`, `family_name`, `preferred_username`,
  `groups`) and `email_verified=true`.
- `OAuth2Client` intersects its requested scopes with the provider's advertised
  scopes and includes `offline_access` when available. It warns, rather than
  fails, when the provider does not advertise `S256`, `authorization_code`, or
  the `code` response type.

Logout follows the provider's capabilities. If RP-initiated logout is
available, the backend redirects to the provider and clears the session and
tokens only at `/api/auth/post-logout`, so a rejected logout does not leave the
browser and provider disagreeing. If the provider has no end-session endpoint,
the backend clears immediately and redirects with 307. The trade-off is that
abandoning the provider's logout page leaves the QuickTicket session active
until the provider redirects back. Logout does not coordinate with
`TokenRefresher`, so a refresh already in flight can re-persist tokens after
logout clears them. Fixing that requires deciding whether logout waits for
refreshes or whether refreshes respect a revocation marker.

The login and logout routes are exempt from CSRF. Both are full-page OAuth
redirects that cannot attach the `x-csrf-token` header. Login CSRF is mitigated
by the state and nonce parameters; logout CSRF is treated as a nuisance rather
than an account-integrity issue.

## Authorization and ticket visibility

`OrganizationController` centralizes the "load organization, load membership,
check permissions" sequence. Missing organizations raise `ORMEntityNotFound`;
missing memberships and insufficient permissions become 403. Routes that need
owner rights call `assert_permissions(OWNER)`.

The controller uses `session.get()`, so it can receive an already-loaded
`OrganizationMember` from the SQLAlchemy identity map. Any route that reuses a
GET option set before authorization must therefore eager-load
`OrganizationMember.permissions`, even if the response model does not need it.
Otherwise `assert_permissions` triggers a lazy load outside the async greenlet.

Permission checks that become SQL expressions must compare the `IntFlag`
bitwise result to a value, as in
`permissions.bitwise_and(OWNER) == OWNER`. Passing the integer result directly
to a boolean expression works on SQLite but is rejected by PostgreSQL.

Ticket routes are private. The list, detail, and check-in routes require
authentication, and `_visible_tickets` restricts results to:

- tickets owned by the caller, anywhere; or
- tickets for events in an organization where the caller has the OWNER
  permission.

The list endpoint also requires at least one entity ID filter, so every query
has a scope to authorize. The detail and check-in endpoints apply the same
visibility predicate and return 404 for tickets outside the caller's reach,
rather than 403, so they do not reveal whether a ticket exists. Check-in then
requires the OWNER permission on the organization hosting the ticket's event,
so a non-owner member who can see their own ticket still receives 403. It
returns 409 when the event is not running (before `starts_at` or after
`ends_at`), and reports that ahead of the already-checked-in conflict, which
also returns 409. The write is guarded by a conditional update so a concurrent
check-in also receives 409 instead of overwriting the arrival time. Any new
ticket filter must be combined with `_visible_tickets`, not replace it.

## Payments and purchase orders

Purchasing runs through Stripe-hosted Checkout with webhook-only fulfillment;
[backend/docs/stripe.md](../../backend/docs/stripe.md) covers configuration,
the request flow, capacity reservations, and ticket cost allocation in full.
At the architecture level: `POST /api/events/{event_id}/checkout` inserts a
pending `purchase_order` that reserves capacity, the webhook route is the only
fulfillment path and is idempotent under replays, unfulfillable paid orders
refund through Stripe with an idempotency key, and per-ticket costs are
allocated by the largest remainder method so tickets always sum to the charge.
Every issued ticket is queued for a receipt email on the request-scoped
`TaskDispatcher`, which dispatches it once the webhook's transaction has
committed; a replayed webhook queues none.

## Pagination

Paginated endpoints use keyset pagination by `created_at` descending. `next` is
the last item's `created_at` only when the page is full; otherwise it is null.
The next request adds `created_at < next`, which is why the key is exclusive.

Each endpoint builds one filtered `query`, then derives `paged_query` by adding
ordering, limit, and the keyset condition. `total` is computed from the original
filtered query with `with_only_columns(count(), maintain_column_froms=True)`, so
joins added by filters remain part of the count. Add new filters to `query`
before deriving `paged_query`; adding them only to the page query makes `total`
disagree with the page.

The known limitation is ties: keyset pagination breaks when at least `limit`
items share the same sort key, because the next request cannot distinguish items
before and after the boundary. `DateTimeFilterParams` uses exclusive `after` and
`before` bounds and rejects `after >= before`.

## Organization analytics

The three analytics routes under `/api/organizations/{organization_id}/analytics/`
are read-only and owner-only: each resolves the organization through
`get_organization_controller` and calls `assert_permissions(OWNER)`, so an
organization member who can read the organization still cannot read its
analytics.

Tickets are counted through `Ticket.event` → `Event.venue`, filtered on
`Venue.organization_id`. A ticket therefore counts for the organization that
hosted the event, not for the buyer's organization or lack of one, and free and
complimentary tickets count like paid ones.

`/tickets-sold` returns a rolling window of UTC calendar days ending today.
`_calculate_start_end_period` produces a half-open `[start, end)` range whose
`end` is tomorrow's date, so the whole current UTC day is included even though
part of it is in the future. `period_start` and `period_end` are the first and
last day of the window, and every day in the window appears in `points`,
zero-filled when no tickets were issued that day. The grouped query returns only
days with tickets, so the route merges those rows into a pre-zero-filled
mapping. SQLite returns the grouped date as an ISO string and psycopg returns a
`date`; `_get_tickets_sold_by_date` normalizes both.

The two ranking routes order deterministically so repeated calls agree: events
by tickets sold descending, then latest `starts_at`, then ID; venues by tickets
sold descending, then `display_name`, then ID. Both exclude rows with no tickets
(`Event.tickets.any()` and an inner join respectively), so `limit` applies after
filtering and an organization with no sales gets an empty list.
`/best-selling-events` reads the deferred `Event.tickets_sold` counter and must
`undefer` it; see
[models.md](../../backend/docs/models.md#deferred-columns).

All three routes declare their policy through `CacheControlDep`; see
[Response caching](#response-caching).

## Rate limiting

Rate limiting is a global dependency, not a route decorator. Rules are evaluated
in declaration order and all matching rules accumulate; a rule with `methods=None`
applies to every method. Paths are matched against `get_route_path()`, which is
relative to the app's `root_path`, so rules are written as `/api/...` and do not
need to know about a deployment prefix.

`apply_request_limit` checks each limit in turn. The first failure produces a
429 with headers for the failed limit. On success it chooses the limit with the
lowest remaining count and re-reads that limit's window stats after the hits, so
`X-RateLimit-Remaining` describes the state after the current request rather
than before it. The headers are written to FastAPI's temporary response and
survive through `preserve_headers`.

The identifier is the user ID for authenticated requests and the client host
otherwise. IPv6 addresses are not normalized to a subnet yet. Storage is a
process-local `MemoryStorage` with a cached sliding-window strategy, so each
worker process has its own counters. Moving to shared limits requires a cache
adapter; the current cache protocol is not one.

## Images and object storage

`ImageService` always converts accepted uploads to JPEG (quality 75, optimized,
progressive). It rejects animated images, files outside the accepted MIME types,
files below 1 kB or above 10 MiB, and images outside 128x128 to 6684x6684.
Pillow's decompression-bomb threshold is halved from its default. CPU work runs
through `anyio.to_thread.run_sync`.

Object keys are content-addressed:

```text
banners/{entity.id}/{sha256(image_bytes)[:32]}.jpeg
thumbnails/{entity.id}/{sha256(image_bytes)[:32]}.jpeg
```

The same bytes for the same entity therefore produce the same key and are
deduplicated by the `(storage_provider_id, object_key)` unique constraint plus
an `ON CONFLICT DO NOTHING` upsert. `StorageProvider` is unique by
`(endpoint, region)` and is created lazily with blank bucket and CDN fields.

Uploads are not atomic across storage and the database. The object is written
first, then a separate session commits the `StorageObject` row. A database
failure leaves an orphaned object; a storage deletion failure leaves a row
pointing at an object that still exists; a database deletion failure after a
successful storage delete leaves a dangling row. Replacing an image deletes the
superseded row and blob after the entity pointer commits, best-effort: a failed
deletion is logged and not retried, and nothing cleans up the other failure
paths above.

Image GET routes return 307 redirects to a signed URL valid for ten minutes.
Signing requires an S3, GCS, or Azure store; memory and file stores can accept
uploads but cannot serve them through `get_url`. Custom S3 endpoints use the
`s3+http[s]://host/bucket` form and are rewritten to a bare endpoint plus bucket
before `from_url`, with path-style requests. `gs://` and `az://` are listed in
settings but not implemented.

Uploads carry `Cache-Control: public, max-age=31536000, immutable`, which is
safe because keys are content-addressed and the object store is a different
origin that serves no cookies. The redirect itself is `private, max-age=300`,
and both 404 branches are `no-store`; see [Response caching](#response-caching).

## Response caching

Routes declare a policy through `CacheControlDep`
(`dependencies/http_cache.py`) instead of writing `Cache-Control` themselves.
The dependency is function-scoped, so its teardown writes the header as the
route function returns and before the response is sent. That is why the header
lands on redirects and on responses built by exception handlers. It overwrites
rather than appends because `preserve_headers` merges headers onto the real
response: two writers would produce `no-store, private, max-age=15`, which
every cache reads as `no-store`.

| Policy                                           | Routes                                                              | Why                                                           |
| ------------------------------------------------ | ------------------------------------------------------------------- | ------------------------------------------------------------- |
| `no-store`                                       | profile, tickets, purchase orders, `/api/auth/validate`, image 404s | scoped to one user, or carries an access token                |
| `private, max-age=15, stale-while-revalidate=45` | event, venue, and organization lists and details                    | user-invariant, and reused across reloads                     |
| `private, max-age=10`                            | an event's tickets-sold count                                       | moves on every purchase                                       |
| `private, max-age=30, stale-while-revalidate=60` | organization analytics                                              | aggregates move only on purchase, and are costly to recompute |
| `private, max-age=300`                           | banner and thumbnail redirects                                      | half the presigned URL lifetime                               |
| `public, max-age=31536000, immutable`            | stored image objects                                                | content-addressed, different origin                           |

Freshness is deliberately under the frontend's 30s react-query staleness window
(`frontend/src/main.tsx`): once react-query considers data stale and refetches,
the HTTP cache must already have expired, or the refetch is answered from the
browser cache and the data silently ages past the window. Organization analytics
is the one group at the boundary, with a 30s freshness equal to the staleness
window; its aggregates move only when a ticket is issued, and
`stale-while-revalidate=60` keeps a reload responsive while the revalidation
runs. Raising any policy above the staleness window makes react-query's refetch
a cache hit, so the frontend must either accept that or shorten the HTTP TTL.

**No API response may be `public`.** `apply_request_limit` is a global
dependency whose identifier resolves `OptionalUserDep`, so every response can
carry a refreshed session cookie: `get_or_refresh_identity` calls
`RegistrationController.register`, which sets `cookie_session.user_id`. RFC 6265
section 3 says a `Set-Cookie` does not stop a cache storing the response, and
Cloudflare edge-caches any `public` response with a positive `max-age`. The
deployment sits behind Cloudflare, whose default cache behavior skips responses
carrying `private`, `no-store`, `no-cache`, `max-age=0`, or `Set-Cookie`, so
`private` is what stops an edge from replaying one user's session cookie to
another. A shared cache only becomes viable once `get_request_identifier` stops
resolving the auth chain, which is why `MaxAge.visibility` is
`Literal["private"]`. No `Vary: Cookie` is sent; it would only fragment caches
that `private` and `no-store` already exclude.

Two tests hold this line. `tests/routers/test_http_cache.py` pins each route's
directive, asserts the user-invariant routes serve identical bodies to signed-in
and anonymous callers, and walks the OpenAPI schema to assert no GET route
serves `public` and no 200 ships without a policy.

The policy assumes Cloudflare's cache level is Standard (extension-based, so
extensionless `/api/*` paths are never edge-cached) and that Browser Cache TTL
does not override origin. Under Cache Everything, any response without
`private` or `no-store` is edge-cached, which is the leak the `no-store` routes
close.

Conditional requests are not implemented. No model has an `updated_at` column,
so `ETag`/`Last-Modified` would need a content hash or a schema change before a
304 can be served.

## Workers and tasks

Task functions are decorated with `@task` and `@injectable`. The worker boots a
full app through the factory with `LifespanManager`, takes the app's exit stack,
and installs an `AsyncTasQ` driver and worker. The worker runs the
`high-priority`, `default`, and `low-priority` queues with concurrency 10.
`InjectableTaskExecutor` wraps each task in `injectable_scope()` so
fastapi-injectable's dependency exit stacks are cleaned up per task.

The worker also attaches the app's sessionmaker to
`Base._asynctasq_session_factory`, which is asynctasq's SQLAlchemy ORM hook.
Task arguments should still be IDs rather than ORM objects. The ORM models are
also dataclasses, so msgspec can serialize a model by its attributes before
asynctasq's ORM hook gets a chance to serialize it by primary key; custom types
such as `Money` and `Point` make that failure visible. Passing IDs avoids the
problem and keeps tasks idempotent and re-readable from the database.

The app lifespan creates an `AsyncTasQIntegration` so routes can dispatch tasks.
Routes queue them on `TaskDispatcherDep` (`dependencies/tasks.py`) instead of
awaiting `.dispatch()` themselves: the request-scoped dispatcher hands them to
the queue when its scope tears down, after the response is sent and after the
function-scoped session has committed, so a task that re-reads what the request
wrote never races the transaction that wrote it.

The queueing call states the guarantee. `on_success()` dispatches only when the
request did not raise, for work describing a write the rollback would undo, such
as a receipt email. `always()` dispatches either way, for work that re-reads the
database when it runs, such as a search document sync. A dispatch that fails is
logged and dropped rather than failing a response that has already been sent.

Tests replace the dispatcher and driver with autouse fixtures, so the suite
never connects to a real queue. Route tests keep the real `TaskDispatcher` and
assert on the mocked dispatcher, which is what keeps the post-commit ordering
under test.

## Search

The backend's read-side search surface is one route: `GET /api/search/config`
returns the public Meilisearch URL and the search-only key, and clients query
Meilisearch themselves. The key is shared through
[`cached_fetch`](#caching-external-resources), so the route normally costs a
cache read rather than a request to Meilisearch.

The write side is a rule every event write follows:

1. A route that changes an event calls `SearchIndexerDep.reindex_event()`.
2. The request-scoped indexer queues one `sync_event(event_id)` per changed
   event on the request's `TaskDispatcher` with `always()`, so it is dispatched
   when the request's dependency scope tears down.
3. That teardown runs after the response is sent and after the function-scoped
   session has committed, so the task never races the transaction.

Only IDs cross the queue; `sync_event` re-reads the event with the eager-load
chain the document needs and replaces the document whole, so duplicate or
reordered tasks converge. A write to an unprovisioned index is refused rather
than allowed to create an index with default settings.

Deployment ordering is part of the contract: `search init-key` and
`search init-indexes` must run before the backend and worker, because neither
provisions anything and the worker cannot write to an index that does not
exist. Compose enforces this with a `search-init` service that the backend and
worker wait on.

See [`search.md`](search.md) for the data flows, the consistency model, the
failure modes, and the deployment topology.

## Known gaps

These are current behaviors that are easy to miss and are candidates for
follow-up work:

- The worker's `create_app_for_dependency_injection()` rebinds
  `db.engine_factory`, but `AsyncEngineDep` was created at import time with
  `Depends(engine_factory)`, so the dependency still points at the original
  factory. The intended `NullPool` and `pool_pre_ping` worker engine settings
  are therefore not applied. This matters for forked worker processes and
  long-lived task connections.
- Concurrent requests can refresh the same OpenID tokens. One request can clear
  the tokens after a failed refresh while another is still using them. Locks
  only work in-process; a queue or scheduled refresher would be needed for
  multiple web servers, at the cost of coupling authentication to a worker.
- Rate-limit counters are process-local, as described above.
- On SQLite, every session in a request shares one connection so nested sessions
  use savepoints instead of deadlocking. A nested commit is a savepoint release
  tied to the request transaction. Concurrent requests still open separate
  connections and can contend for SQLite's single writer, and the worker/CLI
  resolve the sessionmaker once and hold one connection for their process
  lifetime. This is accepted for local development; PostgreSQL uses independent
  connections.
- The per-owner row-count limits (`LOCATION_LIMIT` in `routers/profile.py`,
  `VENUE_LIMIT` in `routers/venues.py`) read `count(*)` and then insert, so two
  concurrent creates can both pass the check and leave the owner one row over
  the limit. No declarative constraint can express "at most N rows per owner",
  because a `CHECK` cannot count rows. Enforcing it in the database would take
  dialect-specific triggers, which `Base.metadata.create_all` (what the test
  suite uses) would not create, and which SQLite's `batch_alter_table` drops
  whenever a later migration rebuilds the table.
- The best-selling venues ranking aggregates every ticket the organization has
  ever sold on each request, because there is no per-venue rollup. Only the
  tickets-sold series is bounded by a date window.
- Keyset pagination cannot page through a tie group at least `limit` items wide.
- Image storage and database updates are not atomic. Replacing an image deletes
  the superseded object best-effort, but a failed upload or delete still leaves
  an orphaned object or dangling row, and nothing retries it.
- Deleting a venue or event does not delete its banner or thumbnail. Both
  `delete_venue` and `delete_event` are 501 stubs, and the storage rows hold no
  reference back to the entity, so deleting the entity would leave its images
  orphaned. Whichever change implements those routes must delete the images
  inline, as image replacement does.
- Only one OpenID identity per user is used by request resolution, even though
  the schema supports multiple.
- No test exercises the real auth chain: `tests/fixtures/app.py` overrides
  `get_user`, so the session-cookie refresh that forbids `public` caching is
  unobservable in the suite. The prohibition is enforced by a type and by the
  OpenAPI walk in `tests/routers/test_http_cache.py`, not by observing a
  cookie.
- Cache freshness is only as good as the object store honoring the metadata
  written at upload time; nothing in the suite can check what Garage or S3
  actually returns for `Cache-Control`.
- `CORSMiddleware` is innermost, so responses short-circuited by outer
  middleware (for example, a CSRF rejection) do not necessarily receive CORS
  headers.
