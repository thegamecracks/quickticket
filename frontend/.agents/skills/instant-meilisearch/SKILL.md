---
name: instant-meilisearch
description: >-
  Connect InstantSearch to Meilisearch with @meilisearch/instant-meilisearch. Use when building the events search UI,
  when a filter, facet, sort, or page count behaves unlike Algolia, when choosing widgets, or when wiring
  /api/search/config. Covers the adapter's param translation and this repo's index settings, not Algolia's product.
---

# InstantSearch over Meilisearch

InstantSearch speaks Algolia; Meilisearch is not Algolia. `instant-meilisearch` is
an **adapter**: it translates the request on the way out and the response on the
way back. Every surprise below is a translation rule or a translation gap, so
debug by asking what the adapter sent.

For widget patterns, hooks, and connectors themselves, read the sibling
`instantsearch` skill. This one covers the layer between it and Meilisearch.

Paths are from `frontend/`.

## Wire the client

1. **Use the hook.** `useSearchClient()` in `src/lib/search.ts` wraps Orval's
   `useGetSearchConfig()` (`GET /api/search/config` → `{ url, api_key }`; the key
   is search-only and public by design) and returns
   `{ searchClient, isPending, isError, error }`. `searchClient` is `undefined`
   until the config loads, so callers branch on `isPending` / `isError` first.
   Done when no other module knows the Meilisearch URL or builds a client.
2. **Pass the client through.** `<InstantSearch indexName="events" searchClient={searchClient}>`
   after the pending and error branches, rendering a skeleton and a failure
   message respectively. The hook caches one client per `(url, api_key)` at
   module level — `primaryKey: 'id'` included — so do not wrap it in your own
   `useMemo`/`useState`, which would only re-look-up the same instance. Done when
   hits render and React logs no missing-key warning.
3. **Add widgets**, checking each against the tables below and
   [`reference/widgets.md`](reference/widgets.md). Done when every filter, facet,
   sort, and page count you render is one the `events` index can serve.

## What the adapter translates

| InstantSearch sends                                               | Meilisearch gets        | Rule                                                                                                      |
| ----------------------------------------------------------------- | ----------------------- | --------------------------------------------------------------------------------------------------------- |
| `query`                                                           | `q`                     |                                                                                                           |
| `hitsPerPage`, `page`                                             | `limit`, `offset`       | scroll mode (default): `limit = hitsPerPage + 1`, `offset = page × hitsPerPage`; the extra hit is dropped |
| `hitsPerPage`, `page`                                             | `hitsPerPage`, `page`   | finite mode (`finitePagination: true`): page is 1-based and the response carries real `totalPages`        |
| `facets`                                                          | `facets`                | the attribute must be in `filterableAttributes`                                                           |
| `facetFilters`                                                    | `filter`                | `attr:value` → `"attr"="value"`; a nested array is an AND of ORs                                          |
| `numericFilters`                                                  | `filter`                | `starts_at:1700000000 TO 1800000000` → `"starts_at" 1700000000 TO 1800000000`; `< > <= >= =` pass through |
| `filters`                                                         | `filter`                | verbatim — the one param written in Meilisearch syntax, e.g. `category != "music"`                        |
| `attributesToSnippet`                                             | `attributesToCrop`      | `description:40` crops to 40 characters                                                                   |
| `snippetEllipsisText`                                             | `cropMarker`            |                                                                                                           |
| `attributesToHighlight`                                           | `attributesToHighlight` | defaults to `['*']`                                                                                       |
| `highlightPreTag` / `highlightPostTag`                            | same                    | default `__ais-highlight__` / `__/ais-highlight__`                                                        |
| `restrictSearchableAttributes`                                    | `attributesToSearchOn`  |                                                                                                           |
| `indexName`                                                       | `indexUid`              | the **first colon** splits off sort rules: `events:starts_at:asc` → index `events`, sort `starts_at:asc`  |
| geo params (`aroundLatLng`, `insideBoundingBox`, `insidePolygon`) | `filter`                | prepended to the filter                                                                                   |

On the way back: `objectID` is copied from `primaryKey`; `_formatted` becomes
`_highlightResult` **and** `_snippetResult`; `nbHits` is Meilisearch's
`estimatedTotalHits`; `nbPages` is derived (`offset / hitsPerPage + 1`, plus one
while a full page came back) unless finite pagination supplies real `totalPages`;
each hit gains `__position` (1-based, for analytics).

## The `events` index

`../backend/src/quickticket/search.py` owns these settings, and
`quickticket search init-indexes` applies them — a settings change reindexes the
whole index, which is why a command provisions them instead of the sync tasks.

- searchable: `display_name`, `description`, `category`, `venue.display_name`,
  `venue.location_name`, `organization.display_name`
- filterable: `category`, `starts_at`, `ends_at`, `ticket_price.amount`,
  `max_attendees`, `venue.id`, `venue.category`, `organization.id`, `_geo`
- sortable: `starts_at`, `created_at`, `ticket_price.amount`
- primary key: `id` (a string); `starts_at`, `ends_at`, `created_at` are epoch
  **seconds**

Documents embed the venue and organization, so `venue.display_name` is
searchable but not filterable, and `venue.id` / `organization.id` are the only
handles for narrowing to one of them. `venues` and `organizations` appear in the
search key's index list but nothing provisions or fills them: a search against
either fails with `index_not_found`.

## Pitfalls

- **Settings gate the request.** Filtering a non-filterable attribute returns 400
  `invalid_search_filter`, faceting one returns `invalid_search_facets`, and
  sorting a non-sortable one returns `invalid_search_sort`. All three surface as
  InstantSearch's error state (`useInstantSearch().error`), not as zero hits.
- **`sortBy` values are index names**, so the list reads `events`,
  `events:starts_at:asc`, `events:ticket_price.amount:desc`. Each suffix's
  attribute must be sortable, and the first colon always splits index from rule.
- **`facetFilters` has no negation.** Algolia's `-value` becomes a literal value
  (`"category"="-music"`); express NOT through `filters`.
- **Range widgets want integers.** `rangeSlider` rejects decimals, and the
  timestamp fields are seconds, so convert before rendering a label.
- **`placeholderSearch: false`** yields zero hits for an empty query with no
  filters; the default `true` shows results in an empty box.
- **`keepZeroFacets: true`** keeps facet values visible at 0, paid for with one
  extra `multiSearch` per index (empty query, filters stripped) that seeds the
  facet distribution for the client's lifetime.
- **The response cache is per client.** Pages are cached by params, so results go
  stale after a reindex until a reload or `searchClient.clearCache()`.
- **Highlight markup lives in `_highlightResult`.** Render with `<Highlight>` /
  `<Snippet>`; the raw field still holds the unhighlighted string.

## References

- [`reference/widgets.md`](reference/widgets.md) — per-widget verdicts, and which
  widgets the `events` index can drive.
- `node_modules/@meilisearch/instant-meilisearch/README.md` — full option list,
  `meiliSearchParams` overrides, param-level compatibility matrix. Byte-identical
  to upstream `main`, so it documents 0.31.5.
- `../backend/docs/agents/search.md` — how the key, indexes, and sync tasks work.

Installed: `@meilisearch/instant-meilisearch` 0.31.5, `react-instantsearch`
7.55.1 (which pins `instantsearch.js` 4.123.1). The README's "guarantees
InstantSearch.js v4.24.1" line is stale text; the v4 line is what matters.
