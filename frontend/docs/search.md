# Search testing

`/search` exercises the frontend's InstantSearch integration end to end: it
builds a client from `GET /api/search/config`, queries the `events` index
directly, and renders the hits with the same `EventCard` used elsewhere. It is
a manual test harness, not part of the nav.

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
`http://localhost:8000/api`. Then open <http://127.0.0.1:5173/search>.

## What to check

| Action                              | Expected                                              |
| ----------------------------------- | ----------------------------------------------------- |
| Empty query                         | All indexed events                                    |
| Venue name (e.g. `Éclair`)          | Only that venue's events                              |
| Description word (e.g. `champagne`) | Events whose description matches                      |
| Nonsense query                      | "No events found."                                    |
| Reset button                        | Query cleared, all events                             |
| View Event                          | Navigates to `/events/:id`, detail loads from the API |

The request goes from the browser straight to Meilisearch
(`POST /multi-search`), not through the backend. In the network panel it
carries `indexUid: "events"` and `limit: 21` for the default 20 hits per page:
the adapter fetches one extra hit to infer whether another page exists.

## Caveats

- **Testing without Meilisearch**: `/search` calls `/api/search/config`, which
  returns `503 Search is unavailable` when Meilisearch is down or the master
  key is wrong. The page renders that message, and the rest of the app keeps
  working because event lists and detail pages use the REST API. Stopping the
  container is the quickest way to exercise the error branch.
- **Empty index**: Meilisearch running with an unprovisioned or empty index
  renders an empty list, not an error. Run `init-indexes` and `reindex`.
- **Stale results after a reindex**: the adapter caches responses per client
  for the page's lifetime. Reload after reindexing to see new documents.
- **No `venues`/`organizations` indexes**: the search key may search them, but
  nothing creates or fills them, so a query against either fails with
  `index_not_found`.
- **The document shape differs from the API**: timestamps are epoch seconds
  and `venue` is embedded and slim. `SearchPage` maps a hit to `EventCardEvent`
  before rendering.
- **No pagination**: the page renders the first 20 hits and no pagination
  widget, so the adapter's scroll-mode page estimate is never displayed.
- **The dataset has no categories**: its events carry `category: ""`, so a
  facet widget added to the page would have nothing to refine until the
  dataset gains categories.
- **No sign-in needed**: the search key is search-only and public by design,
  so the page works signed out.
