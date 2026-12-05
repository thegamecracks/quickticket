import { EVENTS_INDEX, NEWEST_FIRST_INDEX } from './types';

/** The query lives in `?search=` so the address bar stays shareable. */
const SEARCH_PARAM = 'search';

/**
 * Route state is shaped like the index UI state (one entry per index) so that
 * `stateMapping` needs no extra types of its own. `sortBy` never reaches the
 * URL: it is derived from the query in `routeToState`.
 */
type SearchUiState = Record<string, { query?: string; sortBy?: string }>;

/** The query of the first index that has one. There is only ever one index. */
function firstQuery(uiState: SearchUiState): string {
  for (const indexState of Object.values(uiState)) {
    if (indexState.query) return indexState.query;
  }

  return '';
}

function readUrl(): SearchUiState {
  const query = new URLSearchParams(window.location.search).get(SEARCH_PARAM) ?? '';
  return query ? { [EVENTS_INDEX]: { query } } : {};
}

function toUrl(uiState: SearchUiState): string {
  const url = new URL(window.location.href);
  const query = firstQuery(uiState).trim();

  if (query) url.searchParams.set(SEARCH_PARAM, query);
  else url.searchParams.delete(SEARCH_PARAM);

  return `${url.pathname}${url.search}${url.hash}`;
}

let stopListening: (() => void) | undefined;

/**
 * InstantSearch `routing` for `/events`: typing writes the query to `?search=`
 * and browser back/forward reads it back. Writes replace the current entry
 * rather than pushing a new one — search-as-you-type should not fill the
 * history — and keep react-router's `history.state` intact.
 */
export const searchRouting = {
  stateMapping: {
    stateToRoute(uiState: SearchUiState): SearchUiState {
      const query = firstQuery(uiState);
      return query ? { [EVENTS_INDEX]: { query } } : {};
    },
    routeToState(routeState: SearchUiState): SearchUiState {
      const query = firstQuery(routeState);

      // An empty box lists events newest first, matching the REST listing;
      // once there is a query, relevance wins.
      return { [EVENTS_INDEX]: { query, sortBy: query.trim() ? undefined : NEWEST_FIRST_INDEX } };
    },
  },
  router: {
    onUpdate(callback: (routeState: SearchUiState) => void) {
      stopListening?.();

      const listener = () => callback(readUrl());
      window.addEventListener('popstate', listener);
      stopListening = () => window.removeEventListener('popstate', listener);
    },
    read: readUrl,
    write(routeState: SearchUiState) {
      const next = toUrl(routeState);
      const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;

      if (next === current) return;

      window.history.replaceState(window.history.state, '', next);
    },
    createURL: toUrl,
    dispose() {
      stopListening?.();
      stopListening = undefined;
    },
  },
};
