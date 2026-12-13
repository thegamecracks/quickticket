# Backend tests

## Layout

`tests/` mirrors `src/quickticket/` module for module: `models/types.py` →
`tests/models/test_types.py`. `tests/cli/` is the exception, grouping tests by
CLI command group rather than by module, so command group `search` lives in
`tests/cli/test_search.py`.

## Seams

A seam is the public boundary a test observes through. Tests live at these
seams, so a refactor that preserves behavior leaves the suite passing.

| Seam                                                                  | Catches                                                                                                                                                                     | Misses                                                                                      |
| --------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| HTTP routes under `/api`                                              | status codes, payloads, unknown-field rejection, authorization, cookies                                                                                                     | middleware order, app wiring                                                                |
| App factories, middleware, and error handlers                         | middleware order and options, profiling, entity-not-found status codes, engine overrides                                                                                    | a real Uvicorn process                                                                      |
| Builtin frontend pages                                                | rendered page content for anonymous and authenticated users                                                                                                                 | template internals                                                                          |
| `StripeService` (over a fake client)                                  | wire parameters, signature verification, refund idempotency key, unconfigured 503                                                                                           | the Stripe SDK transport                                                                    |
| `TokenValidator` (real RSA-signed JWTs)                               | signature, issuer, audience, expiry, required claims, email verification                                                                                                    | provider discovery and JWKS fetching                                                        |
| Redirect URI dependencies                                             | allowed, default, and rejected login/post-logout targets                                                                                                                    | cookie encryption and transport                                                             |
| Cache backends and `get_cache`                                        | Redis adapter calls, SQLite delete/pop, URL selection, unsupported schemes                                                                                                  | a real Redis server                                                                         |
| `get_object_store`                                                    | store type and config per URL, unconfigured 501, state cache                                                                                                                | real cloud storage                                                                          |
| `get_async_sessionmaker`                                              | SQLite request-scoped vs. engine-bound sessionmaker                                                                                                                         | actual Postgres connections                                                                 |
| `setup_logging`, `stream_supports_colour`                             | verbosity levels, handler and formatter choice, ANSI output, docker detection                                                                                               | a real terminal or docker environment                                                       |
| `ImageService.upload_banner`, `upload_thumbnail`, `get_url`, `delete` | image processing, dedupe, object key layout, best-effort cleanup                                                                                                            | request validation                                                                          |
| `get_request_limits`                                                  | rule matching (method, route shape, root path) given a supplied rule table                                                                                                  | enforcement (covered by the 429 tests)                                                      |
| Paging params and `assert_keyset_walk`                                | filter bounds, keyset continuity, page invariants                                                                                                                           | per-endpoint ordering                                                                       |
| Auth routes, driven with the client's cookie jar                      | PKCE verifier against its challenge, state/nonce binding, session and flow cookies, registration side effects, token refresh, logout ending the session                     | JWT signatures and claims (covered at `TokenValidator`)                                     |
| `get_cookie_session` (stub `Request`)                                 | which attributes are written back to the session, cleared login removal, malformed session reset                                                                            | cookie transport, encryption, middleware order                                              |
| `get_email_sender`, `SMTPEmailSender.send`, `LogEmailSender.send`     | sender selection and caching, `From` handling, SMTP connection kwargs, TLS mode mapping, partial errors                                                                     | real SMTP auth/TLS handshake, log wording                                                   |
| `send_ticket_receipt(ticket_id).run()`                                | eager loading, recipient/subject/parts, HTML escaping, unknown-ticket no-op, send-error propagation                                                                         | dispatch/serialization, worker retry policy                                                 |
| `POST /api/webhooks/stripe`                                           | one receipt task per issued ticket, none for replayed, refunded, or at-capacity orders                                                                                      | worker execution, SMTP, the email itself                                                    |
| `TaskDispatcher` and `get_task_dispatcher`                            | queue order (always-queued first), dispatching only always-queued tasks for a request that raised, clearing the queues, logging a failed dispatch without stopping the rest | task serialization, the real driver, commit ordering (a property of the dependency's scope) |
| `sync_event(event_id).run()`                                          | the document sent to Meilisearch (fields, epoch timestamps, `_geo`), delete on a missing row, unconfigured-search no-op, rejected-write and failed-task errors              | dispatch/serialization, worker retry policy                                                 |
| `SearchIndexer.reindex_event`                                         | de-duplication by entity ID, one queued sync per event, queuing nothing when search is unconfigured                                                                         | the dispatch itself (covered by `TaskDispatcher`), commit ordering                          |
| `SearchClient` operations                                             | retry classification (5xx, 429, transport), deadline exhaustion, expected 404/409, master-key and malformed translation, task waiting and its failures                      | per-policy reconcile branches, document shape                                               |
| `quickticket search` commands via `CliRunner`                         | settings from env, the unconfigured guard, the settings the backend is built with, `SearchError` as exit code 1                                                             | a real Meilisearch, process exit codes, log output                                          |

Assert through a seam: read the response body, or the value the service method
returns. When a behavior is only visible behind a private helper, move the
assertion up to the nearest seam in the table rather than importing the helper.

To list the private imports from `src/` that the suite still makes:

```sh
uv run ruff check --preview --select PLC2701 tests/
```

Every hit is either a bug or one of the four accepted exceptions below.

Assert the behavior at the seam in the right column instead of at these
internals:

| Internal                                      | Assert instead                                                |
| --------------------------------------------- | ------------------------------------------------------------- |
| `_process_image`                              | `ImageService` results, or the image route                    |
| `MAX_*` and `MIN_*` constants                 | the rejection the limit produces                              |
| Response field counts (`len(data) == 13`)     | the response key set, or the fields that matter               |
| `inspect.signature`, `str(stmt.compile(...))` | the behavior the signature or SQL enables                     |
| `TokenValidator`, `OAuth2Client.fetch_token`  | the auth flow's outcome, with the provider faked at discovery |

Four accepted exceptions, where no seam observes the behavior:
`_create_ratelimit_headers` in `tests/dependencies/test_ratelimits.py` (pure
header math), the Postgres branch of `_build_storage_object_upsert` in
`tests/dependencies/test_images.py` (production dialect; SQLite-backed tests
never reach it, so the test asserts the compiled statement's `ON CONFLICT`
clause instead), `_get_tickets_sold_by_date` in
`tests/routers/test_analytics.py` (dialect result shapes; no route seam produces
both, so the test stubs the session and feeds the helper an ISO string for
SQLite and a `date` for psycopg), and the Postgres UUID compiler in
`tests/models/test_types.py` (production dialect; SQLite never emits the
`uuidv7()` default, so the test compiles `CREATE TABLE` for Postgres).

`ordered_collection` in `tests/routers/test_paging.py`, and `ordered_tickets`
and `filtered_tickets` in `tests/routers/test_tickets.py`, are not private
imports, but they recompute the server's sort and filters from the dataset
rows, so those paging assertions can agree with the code by construction. That
is deliberate: the dataset's timestamps are unique and its ID order disagrees
with its creation order, so an endpoint that sorted by the wrong column would
still fail.

### Not yet covered

Deliberate gaps, each a candidate seam when its area changes:

- `worker.py`, `cli.py`'s `worker` command, and task serialization:
  `search init-key`, `search init-indexes`, `search reindex`,
  `send_ticket_receipt`, and `sync_event` are covered when run directly, and the
  events and webhook routes assert the tasks they dispatch, but no test runs a
  real worker. The autouse asynctasq fixtures below are the only coverage of
  the queue itself.
- `_parse_token` in `dependencies/auth/tokens.py` is an unused helper.
- The `AccessToken`-only registration branches in
  `dependencies/auth/users.py` are unreachable while every route passes an
  `IdToken`.
- The abstract `JSONBSerializer` methods, and `assert_never()` in
  `models/types.py`'s `TZDateTime` (it is called without its required
  argument, so it raises `TypeError` rather than asserting).
- The import-time model guard in `search/documents.py` and the organization
  owner race in `routers/organizations.py`; the partial unique index is
  asserted by `tests/alembic/test_schema.py`.
- `models/tickets.py`: ticket counting is covered through
  `GET /events/{id}/tickets-sold`; the model has no direct tests.

## Fixtures

Shared fixtures live in `tests/fixtures/`, grouped by purpose. `tests/conftest.py`
only registers them as pytest plugins.

- `make_session` uses `expire_on_commit=False`, and `dataset`/`dataset_loader.dataset`
  are the same per-test object, so ORM objects keep their Python-side attributes
  after `dataset_loader.load()`. Build expected payloads from the seeded objects
  rather than hardcoding values; seeded events rely on model defaults
  (`max_attendees=0`, `ticket_price=Money(amount=0, currency="CAD")`, `tickets=[]`).
- Pydantic value types serialize straight to JSON: compare `Money`/`Point`
  expectations via `.model_dump()`. `Currency` is a `StrEnum` and compares equal
  to its string value.
- Path params typed as `UUID` return 422 for malformed strings and 404 only for
  well-formed-but-missing IDs. For a 404, pass a valid UUID absent from the
  dataset (e.g. `00000000-0000-0000-0000-000000000000`).
- Assert exact status codes (`assert response.status_code == 200`) rather than
  `raise_for_status()`; compare the response key set when validating payloads.
- The `client` fixture speaks `https://test`. The app marks its cookies
  `Secure`, and an http client silently drops them, so a multi-request flow
  would fail at the second request with a missing cookie.
- `make_traveller` freezes the clock (`time_machine.travel(..., tick=False)`) at
  the instant it is given and stops every traveller it made at teardown. Freeze
  once per test and `shift` that traveller to advance time; freeze again only
  for a second, unrelated instant. A test that needs one static instant and no
  shifting should use the `@time_machine.travel(...)` decorator instead. Frozen
  clocks only reach Python callers: pydantic's `FutureDatetime`, obstore's
  signing, and SQLite's `CURRENT_TIMESTAMP` keep reading the real clock.
- `tests/dataset.py` is large; don't read it end-to-end. The `dataset` fixture
  exposes `Dataset` sequences (`users`, `locations`, `organizations`,
  `organization_members`, `venues`, `events`, `tickets`). Filter those in a
  short `uv run python` snippet when you need to know which rows exist, and
  `grep -n` for a specific ID when you need the full row definition:

  ```sh
  uv run python - <<'PY'
  from tests.dataset import create_test_models

  dataset = create_test_models()
  location_owners = {location.user_id for location in dataset.locations}
  members = {member.user_id for member in dataset.organization_members}
  print([user.id for user in dataset.users if user.id not in location_owners | members])
  PY
  ```

### Inspecting a response

To read a real response body, write a temporary test that uses the `client`
fixture and run it with `-s`:

```sh
uv run pytest tests/tmp_probe.py -q -s
```

Delete the file once the assertion is written. This beats guessing at error
messages or reading library source.

### Auth

`tests/routers/test_auth.py` fakes the network boundary, not the client: the
`openid_provider` fixture supplies a discovery document (and
`openid_provider_without_logout` drops `end_session_endpoint` to exercise the
fallback), so `OAuth2Client` really builds the authorization URL, and
`auth_settings` adds the OpenID and frontend settings the flow reads. The
post-login tests also fake `OAuth2Client.fetch_token` and `TokenValidator`, then
assert what the route wrote: cookies, the cached verifier, and the registered
rows.

`complete_login_with_real_auth` completes a login and drops the `get_user`
override, so later requests resolve the user from the session cookie instead of
`AuthController`. To drive the refresh path, `expire_stored_tokens` swaps in an
`ExpiredTokenValidator` and the test fakes `OAuth2Client.refresh_token`.
Resolving `get_or_refresh_identity` always builds the OAuth2 client, so even an
anonymous request needs `openid_provider`; add `fake_token_validator` when the
test must not fetch the provider's JWKs.

`AuthController` in `tests/fixtures/auth.py` still replaces `get_user` for every
other test. To exercise the real resolution, delete that override with
`monkeypatch.delitem(app.dependency_overrides, get_user)`.

Sessions are signed and encrypted on the wire, so the route tests assert what
the session _means_ (a 401 after logout) and `tests/dependencies/test_session.py`
asserts what the dependency writes back, rather than decrypting `Set-Cookie`
headers. Pinning the envelope belongs in `tests/test_app.py`.

### Search

`use_search` configures the app's search settings, and optionally installs a
`FakeSearchBackend`, returning the fake so a test can assert the operations the
app sent. Pass `None` to leave search unconfigured. `tests/search/test_client.py`
tests the seam over the fake, `tests/search/test_backend.py` tests the SDK
adapter against `httpx2.MockTransport` — the only place that patches the SDK's
private HTTP client — and `tests/search/test_provision.py` and
`test_reindex.py` drive the policies over the fake.
`tests/search/test_documents.py` pins the event document and the index settings
derived from it.

### asynctasq

`asynctasq_dispatcher` and `asynctasq_driver` are autouse so that no test
connects a real driver or dispatches to a real queue.
`tests/dependencies/test_tasks.py` asserts that wiring, so a change to either
fixture fails there instead of reaching for a live driver.

Routes dispatch through `TaskDispatcherDep`, which the route tests leave in
place: the dispatch assertions read the autouse mock, so the real queuing and
post-commit teardown stay under test at the route seam. The task tests call
`.run()` directly and fake `aiosmtplib.send` or override `get_email_sender`, so
they never connect to SMTP, dispatch a task, or simulate a retry.
