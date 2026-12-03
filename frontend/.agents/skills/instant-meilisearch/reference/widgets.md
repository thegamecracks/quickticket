# Widgets

✅ works as in the Algolia docs · ⚠️ works with a Meilisearch caveat · ❌
unsupported, so pick a different widget.

| Widget                                                                                                     |     | Caveat                                                                                                            |
| ---------------------------------------------------------------------------------------------------------- | --- | ----------------------------------------------------------------------------------------------------------------- |
| `instantsearch`, `index`, `middleware`, `renderState`, `routing`, `panel`                                  | ✅  | `numberLocale` is ignored                                                                                         |
| `searchBox`                                                                                                | ✅  | `showReset` and `showSubmit` do nothing                                                                           |
| `hits`, `hitsPerPage`, `voiceSearch`, `currentRefinements`, `clearRefinements`, `toggleRefinement`         | ✅  |                                                                                                                   |
| `highlight`, `snippet`                                                                                     | ✅  | `snippet` needs the attribute in `attributesToSnippet`                                                            |
| `infiniteHits`                                                                                             | ⚠️  | no `showPrevious`, no `cache`                                                                                     |
| `pagination`                                                                                               | ⚠️  | page counts are a guess unless `finitePagination: true`                                                           |
| `stats`                                                                                                    | ⚠️  | `nbHits` is Meilisearch's `estimatedTotalHits`                                                                    |
| `sortBy`                                                                                                   | ⚠️  | values are index names: `events`, `events:starts_at:asc`                                                          |
| `refinementList`                                                                                           | ⚠️  | no `sortBy` (use `transformItems`); `searchable` is worth a try, see below                                        |
| `menu`, `menuSelect`                                                                                       | ⚠️  | no `sortBy` (use `transformItems`)                                                                                |
| `hierarchicalMenu`, `breadcrumb`                                                                           | ⚠️  | needs flat `lvl0…lvlN` fields in `filterableAttributes`; no `separator`, no `showParentLevel`                     |
| `rangeSlider`                                                                                              | ⚠️  | integers only, attribute must be filterable                                                                       |
| `rangeInput`, `numericMenu`, `ratingMenu`                                                                  | ✅  | attribute must be filterable and numeric                                                                          |
| `configure`                                                                                                | ⚠️  | only params the adapter translates reach Meilisearch — see the table in `SKILL.md`                                |
| `geoSearch`                                                                                                | ⚠️  | needs `_geo` and a Google Maps key; `builtInMarker` and `customHTMLMarker` are unverified                         |
| `insights`                                                                                                 | ⚠️  | Algolia's pipeline; the first-party path is Meilisearch analytics metadata (`getAnalyticsMetadata`, `__position`) |
| `autocomplete`                                                                                             | ❌  | deprecated in InstantSearch; Meilisearch ships `@meilisearch/autocomplete-client`                                 |
| `configureRelatedItems`, `answers`, `queryRuleCustomData`, `queryRuleContext`, `relevantSort`, `analytics` | ❌  | depend on Algolia features Meilisearch lacks (rules, optional filters, virtual replicas)                          |

`searchable` on `refinementList`: the README calls it unsupported, yet 0.31.5
implements `searchForFacetValues` against Meilisearch's facet-search API. Verify
against the instance before ruling it out.

## What the `events` index can drive

- `refinementList` or `menu` on `category` and `venue.category`; `menu` on
  `venue.id` or `organization.id` to narrow to one venue or organization.
- `rangeInput` or `numericMenu` on `starts_at` (seconds), `ticket_price.amount`,
  and `max_attendees`.
- `sortBy` over `starts_at`, `created_at`, `ticket_price.amount`.
- `geoSearch` on `_geo`, which the backend only writes for venues that have
  coordinates.
- Free-text search over `display_name`, `description`, `category`, and the venue
  and organization names.

`hierarchicalMenu` and `ratingMenu` have no data behind them: documents carry no
`lvl0…lvlN` fields and no numeric rating.
