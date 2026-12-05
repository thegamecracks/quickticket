# Search testing

`/events` searches through Meilisearch when it is available and falls back to
the REST feed when it is not. The page builds a client from
`GET /api/search/config`, queries the `events` index directly, and renders the
hits with the same `EventCard` as the fallback list.

## What you need

- Docker for Meilisearch, `uv` for the backend, `bun` for the frontend.
- A database with events in it. The index is rebuilt from the database, so
  neither half alone gives the page anything to show.

## Start Meilisearch

```sh
docker compose up -d search
```

The full stack also runs `search-init`, which provisions the search-only key
and the indexes. Starting Meilisearch on its own means provisioning it
yourself, once per instance:

```sh
cd backend
export BACKEND__SEARCH__URL=http://127.0.0.1:7700
export BACKEND__SEARCH__PUBLIC_URL=http://127.0.0.1:7700
export BACKEND__SEARCH__MASTER_API_KEY=SearchMasterAPIKey
uv run quickticket search init-key
uv run quickticket search init-indexes
```

Both commands reconcile, so re-running them is safe.

## Seed and index events

The test dataset writes rows straight to the database, bypassing the event
routes that normally dispatch a search sync, so index it explicitly:

```sh
cd backend
export BACKEND__DB__URL="sqlite+aiosqlite:///quickticket.db"
uv run alembic upgrade head
uv run python -m tests.scripts.insert_data -y
uv run quickticket search reindex
```

- `insert_data` is an upsert and can be re-run. Without `-y` it only logs the
  database it selected and exits.
- `search reindex` refuses to run unless the `events` index already exists,
  and reports how many documents it indexed and pruned.
- Any direct database write needs a reindex. Routes that create or update an
  event dispatch their own sync through the worker, so they do not.

## Run the app

```sh
cd backend && uv run fastapi dev          # with the search env vars above
cd frontend && bun run dev
```

`frontend/.env` must point `VITE_API_URL` at the backend, e.g.
`http://localhost:8000/api`. Then open <http://127.0.0.1:5173/events>.

## What to check

| Action                                   | Expected                                                      |
| ---------------------------------------- | ------------------------------------------------------------- |
| Empty query                              | All indexed events, newest first — the order of `GET /events` |
| Venue name (e.g. `Éclair`)               | Only that venue's events                                      |
| Description word (e.g. `champagne`)      | Events whose description matches, ranked by relevance         |
| Nonsense query                           | "No events found."                                            |
| Reset button                             | Query cleared, newest first again                             |
| `Load more`                              | Ten more hits per click, then "That's all the events"         |
| Type, then check the address bar         | `?search=<query>`, restored on reload and on browser back     |
| View Event                               | Navigates to `/events/:id`, detail loads from the API         |
| Stop the container, then search          | Notice "Event searching is offline…" over the REST list       |
| `Try again` after starting the container | Search UI returns, with the query it had                      |
| Reload with the container stopped        | REST list without a search box and without the notice         |

The request goes from the browser straight to Meilisearch
(`POST /multi-search`), not through the backend. In the network panel it
carries `indexUid: "events"` and `limit: 11` for the 10 hits per page
(`PAGE_SIZE`): the adapter fetches one extra hit to infer whether another page
exists.

## Caveats

- **Two ways to be offline.** `GET /api/search/config` answers `503 Search is
  unavailable` when Meilisearch is down, but the search-only key is cached for
  a minute (`SEARCH_KEY_TTL`) and a failed fetch is remembered for a minute
  (`ERROR_TTL`), so the config can keep answering `200` after Meilisearch
  stops. The browser then fails on `multi-search` and the page falls back with
  the notice instead of silently.
- **An unconfigured backend is not retried.** With no search settings in the
  environment the config answers `501 Search is not configured (.env)`, which
  `useSearchClient()` treats as terminal: one request, then the fallback. A
  `503` (or any failure without a status) keeps TanStack Query's default
  retries, because it may be a restart rather than a missing setting.
- **The notice needs a user action.** "Try again" refetches the config and
  remounts the search UI with the adapter's response cache cleared; a failed
  fetch is remembered for a minute, so retrying immediately after starting the
  container can still fail.
- **Empty index**: Meilisearch running with an unprovisioned or empty index
  renders an empty list, not an error. Run `init-indexes` and `reindex`.
- **A missing index is an error, not a fallback.** Searching an index that was
  never provisioned renders "Search failed: … `events` not found"; the page
  keeps its search UI, because the fallback is for Meilisearch being
  unreachable, not for a broken deployment.
- **Stale results after a reindex**: the adapter caches responses per client
  for the page's lifetime. Reload after reindexing to see new documents.
- **No `venues`/`organizations` indexes**: the search key may search them, but
  nothing creates or fills them, so a query against either fails with
  `index_not_found`.
- **Ordering is an index name.** The adapter ignores Algolia's `sortBy` search
  parameter and only reads the `attribute:direction` suffix of the index, so
  the empty-query ordering is `events:created_at:desc` and a query goes back to
  plain `events` for relevance.
- **The document shape differs from the API**: timestamps are epoch seconds
  and `venue` is embedded and slim. `src/features/events/search/types.ts` maps
  a hit to `EventCardEvent` before rendering.
- **No pagination widget**: results use `useInfiniteHits` with the shared
  `LoadMoreButton`, so the adapter's scroll-mode page estimate is never
  displayed.
- **The dataset has no categories**: its events carry `category: ""`, so a
  facet widget added to the page would have nothing to refine until the
  dataset gains categories.
- **No sign-in needed**: the search key is search-only and public by design,
  so the page works signed out.
