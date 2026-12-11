# Search

`/events` searches through Meilisearch when it is available and falls back to
the REST feed when it is not. The page builds a client from
`GET /api/search/config`, queries the `events` index directly, and renders the
hits with the same `EventCard` as the fallback list.

This page covers how that page is wired and how to test it by hand. The
backend's side, the write path, and the deployment are in
[`docs/architecture/search.md`](../../docs/architecture/search.md) and
[`backend/docs/search.md`](../../backend/docs/search.md).

## How the page is wired

`/events` has two renderers and chooses between them from the config request
rather than from a search request, so it never mounts search only to replace it
with the feed on the first query.

```mermaid
flowchart LR
    load["GET /api/search/config"] --> pending{"config loaded?"}
    pending -- "pending" --> skeleton["skeleton grid"]
    pending -- "501, or still failing" --> feed["REST EventFeed<br/>no search box"]
    pending -- "200" --> search["EventSearch<br/>InstantSearch"]
    search --> outcome{"search outcome"}
    outcome -- "hits, or none" --> grid["EventGrid<br/>or 'No events found.'"]
    outcome -- "Meilisearch answered<br/>with an error" --> inline["'Search failed: …'<br/>search UI stays"]
    outcome -- "never reached<br/>Meilisearch" --> notice["SearchOfflineNotice<br/>+ REST EventFeed"]
    notice -- "Try again" --> load
```

| File                                             | Responsibility                                                      |
| ------------------------------------------------ | ------------------------------------------------------------------- |
| `src/lib/search.ts`                              | `useSearchClient()`: reads the config, keeps one adapter per config |
| `features/events/EventsPage.tsx`                 | picks search or feed, remounts search on retry, owns the notice     |
| `features/events/search/EventSearch.tsx`         | `InstantSearch`, search, default ordering, and the offline watcher  |
| `features/events/search/EventFilters.tsx`        | category, venue location, date, and price refinements               |
| `features/events/search/EventSort.tsx`           | the sort menu                                                       |
| `features/events/search/EventSearchResults.tsx`  | infinite hits, and Meilisearch's own errors shown inline            |
| `features/events/search/routing.ts`              | search, filter, and sort state in the address bar                   |
| `features/events/search/types.ts`                | index names, sort options, filter attributes, and the hit shape     |
| `features/events/search/errors.ts`               | tells an answer from Meilisearch apart from a transport failure     |
| `features/events/search/SearchOfflineNotice.tsx` | the "offline" notice and its retry                                  |
| `features/events/EventFeed.tsx`                  | the REST fallback, which has no search of its own                   |

The details that are easy to undo by accident:

- The adapter caches responses per client for the client's lifetime, so
  `useSearchClient()` keeps one adapter per `(url, key)` in a module-level map.
  Rebuilding it on a render or remount would reset search state and refetch
  pages it already has. Retrying therefore clears the cache explicitly before
  remounting the UI.
- `501` is terminal: the deployment has no search settings, so retrying only
  delays the fallback. Every other config failure keeps TanStack Query's
  default retries, because a backend restart is transient.
- The URL is the search state's source of truth. `routing.ts` writes search,
  filter, and sort parameters with `replaceState` (search-as-you-type should
  not fill the history) and listens for `popstate` to read them back.
- Ordering is the index name, not a parameter. `@meilisearch/instant-meilisearch`
  ignores Algolia's `sortBy` and reads the `attribute:direction` suffix after
  the first colon of the index name, so the page changes that suffix for
  relevance, newest, event time, and price without provisioning more indexes.
- Category, date, and price filters are InstantSearch refinements. The venue
  location filter is a Places autocomplete narrowed to a Meilisearch
  `_geoRadius` around the picked place, injected through `Configure filters`
  because `_geoRadius` is the only expression that may use the reserved `_geo`
  coordinates. It needs a `MapsProvider` with the `places` library, shares
  through `near`/`lat`/`lng`/`radius` URL params, and shows no counts because
  a radius has no facet to count. Events at venues without coordinates never
  match a radius.
- Price tiers use `useNumericMenu`, and the date range writes refinements
  through `setIndexUiState` while keeping `useRange` mounted to translate the
  uiState into filters. The Range connector's own `refine` is unusable here:
  it validates the requested bounds against the current results' facet
  statistics, so a range past the newest visible event or a tier above the
  top visible price is silently dropped, and it reports unrefined bounds as
  `±Infinity`, which no fixed tier can match.
- `PAGE_SIZE` is passed as `hitsPerPage`, and the adapter requests one hit more
  so it can tell whether another page exists.

## Testing

### What you need

- Docker for Meilisearch, `uv` for the backend, `bun` for the frontend.
- A database with events in it. The index is rebuilt from the database, so
  neither half alone gives the page anything to show.

### Start Meilisearch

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

### Seed and index events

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
- Seeded events cycle through a sample of categories (Music, Technology, Art,
  Food, and Community), so the category facet has values to filter.

### Run the app

```sh
cd backend && uv run fastapi dev          # with the search env vars above
cd frontend && bun run dev
```

`frontend/.env` must point `PUBLIC_API_URL` at the backend, e.g.
`http://localhost:8000/api`. Then open <http://127.0.0.1:5173/events>.

### What to check

| Action                                   | Expected                                                      |
| ---------------------------------------- | ------------------------------------------------------------- |
| Empty query                              | All indexed events, newest first — the order of `GET /events` |
| Venue name (e.g. `Éclair`)               | Only that venue's events                                      |
| Description word (e.g. `champagne`)      | Events whose description matches, ranked by relevance         |
| Nonsense query                           | "No events found."                                            |
| Reset button                             | Query cleared, newest first again                             |
| Category checkboxes                      | Only events in the selected categories remain                 |
| Venue location search                    | Only events at matching venue/city values remain              |
| Date range                               | Only events starting within the inclusive range remain        |
| Price tiers                              | Only events in the selected cents-based tier remain           |
| Sort by event time or price              | Hits reorder by the selected attribute and direction          |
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
- **Re-run `init-indexes` after filterable changes.** `venue.location_name`
  only became filterable with the venue location filter, and Meilisearch
  reindexes when filterable attributes change. An index created before that
  change rejects venue refinement until `quickticket search init-indexes` runs.
- **A missing index is an error, not a fallback.** Searching an index that was
  never provisioned renders "Search failed: … `events` not found"; the page
  keeps its search UI, because the fallback is for Meilisearch being
  unreachable, not for a broken deployment.
- **Stale results after a reindex**: the adapter caches responses per client
  for the page's lifetime. Reload after reindexing to see new documents.
- **No `venues`/`organizations` indexes**: the search key may search them, but
  nothing creates or fills them, so a query against either fails with
  `index_not_found`.
- **Ordering is an index name, not a parameter.** The adapter ignores Algolia's
  `sortBy` search parameter and splits the index name at its first colon into
  the index UID and a `sort` value, so `events:created_at:desc` searches
  `events` sorted by `created_at` descending. No attribute-suffixed indexes are
  provisioned; the sortable attributes already live on `events`.
- **The document shape differs from the API**: timestamps are epoch seconds
  and `venue` is embedded and slim. `src/features/events/search/types.ts` maps
  a hit to `EventCardEvent` before rendering.
- **No pagination widget**: results use `useInfiniteHits` with the shared
  `LoadMoreButton`, so the adapter's scroll-mode page estimate is never
  displayed.
- **Price filters ignore currency.** Tiers such as "Under $25" compare the raw
  `ticket_price.amount` in the event's own currency's smallest unit, and their
  dollar labels assume a single currency. The seeded dataset is all CAD; with
  mixed currencies, price tiers and price sorting are not comparable.
- **No sign-in needed**: the search key is search-only and public by design,
  so the page works signed out.
