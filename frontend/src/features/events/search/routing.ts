import { dateInputToEpoch, endDateInputToEpoch, epochToDateInput } from './filters';
import { DEFAULT_GEO_RADIUS_KM, type EventGeoRefinement } from './geo';
import { EVENT_ATTRIBUTES, EVENTS_INDEX, NEWEST_FIRST_INDEX, SORT_OPTIONS } from './types';

/**
 * The subset of InstantSearch's `UiState` this page reads and writes.
 * react-instantsearch does not export that type, so it is mirrored here.
 */
export type EventIndexUiState = {
  query?: string;
  sortBy?: string;
  page?: number;
  refinementList?: Record<string, string[]>;
  range?: Record<string, string>;
  numericMenu?: Record<string, string>;
  geo?: EventGeoRefinement;
};

export type EventSearchUiState = Record<string, EventIndexUiState>;

const SEARCH_PARAM = 'search';
const SORT_PARAM = 'sort';
const CATEGORY_PARAM = 'category';
const NEAR_PARAM = 'near';
const LAT_PARAM = 'lat';
const LNG_PARAM = 'lng';
const RADIUS_PARAM = 'radius';
const FROM_PARAM = 'from';
const TO_PARAM = 'to';
const PRICE_MIN_PARAM = 'priceMin';
const PRICE_MAX_PARAM = 'priceMax';

const SORT_VALUES: Set<string> = new Set(SORT_OPTIONS.map((option) => option.value));

function firstIndexState(uiState: EventSearchUiState): EventIndexUiState {
  return Object.values(uiState)[0] ?? {};
}

function parseRange(value: string | null): [number | undefined, number | undefined] | undefined {
  if (!value) return undefined;

  const parts = value.split(':');
  if (parts.length !== 2) return undefined;

  const min = parts[0] ? Number(parts[0]) : undefined;
  const max = parts[1] ? Number(parts[1]) : undefined;
  if ((parts[0] && !Number.isFinite(min)) || (parts[1] && !Number.isFinite(max))) return undefined;
  if (min === undefined && max === undefined) return undefined;

  return [min, max];
}

function readRange(
  params: URLSearchParams,
  minParam: string,
  maxParam: string,
): [number | undefined, number | undefined] | undefined {
  return parseRange(
    params.has(minParam) || params.has(maxParam) ? `${params.get(minParam) ?? ''}:${params.get(maxParam) ?? ''}` : null,
  );
}

function writeRange(
  params: URLSearchParams,
  minParam: string,
  maxParam: string,
  range: [number | undefined, number | undefined] | undefined,
): void {
  if (range) {
    if (range[0] !== undefined) params.set(minParam, String(range[0]));
    else params.delete(minParam);
    if (range[1] !== undefined) params.set(maxParam, String(range[1]));
    else params.delete(maxParam);
  } else {
    params.delete(minParam);
    params.delete(maxParam);
  }
}

function rangeString(min: number | undefined, max: number | undefined): string {
  return `${min ?? ''}:${max ?? ''}`;
}

/**
 * The `numericMenu` value for a price range. An exact range (`0` to `0`, the
 * free tier) uses the widget's equality form `"0"`; every other range uses
 * `"min:max"`, with empty sides for open-ended tiers.
 */
function priceRangeToMenuValue(range: [number | undefined, number | undefined]): string | undefined {
  const [min, max] = range;
  if (min === undefined && max === undefined) return undefined;
  if (min !== undefined && min === max) return String(min);
  return rangeString(min, max);
}

/** The price range a `numericMenu` value stands for: `"0"` is exact, `"min:max"` is bounded. */
function menuValueToPriceRange(value: string): [number | undefined, number | undefined] | undefined {
  if (!value) return undefined;
  if (!value.includes(':')) {
    const exact = Number(value);
    return Number.isFinite(exact) ? [exact, exact] : undefined;
  }
  return parseRange(value);
}

function readDateRange(params: URLSearchParams): [number | undefined, number | undefined] | undefined {
  const from = params.has(FROM_PARAM) ? dateInputToEpoch(params.get(FROM_PARAM) ?? '') : undefined;
  const to = params.has(TO_PARAM) ? endDateInputToEpoch(params.get(TO_PARAM) ?? '') : undefined;
  if (from === undefined && to === undefined) return undefined;
  return [from, to];
}

function readGeoRefinement(params: URLSearchParams): EventGeoRefinement | undefined {
  const label = params.get(NEAR_PARAM);
  const latParam = params.get(LAT_PARAM);
  const lngParam = params.get(LNG_PARAM);
  if (!label || latParam === null || lngParam === null) return undefined;

  const lat = Number(latParam);
  const lng = Number(lngParam);
  const radiusKm = Number(params.get(RADIUS_PARAM) ?? DEFAULT_GEO_RADIUS_KM);
  if (!Number.isFinite(lat) || Math.abs(lat) > 90) return undefined;
  if (!Number.isFinite(lng) || Math.abs(lng) > 180) return undefined;
  if (!Number.isFinite(radiusKm) || radiusKm <= 0 || radiusKm > 500) return undefined;

  return { label, lat, lng, radiusKm };
}

function writeGeoRefinement(params: URLSearchParams, geo: EventGeoRefinement | undefined): void {
  if (geo) {
    params.set(NEAR_PARAM, geo.label);
    params.set(LAT_PARAM, String(geo.lat));
    params.set(LNG_PARAM, String(geo.lng));
    params.set(RADIUS_PARAM, String(geo.radiusKm));
  } else {
    for (const param of [NEAR_PARAM, LAT_PARAM, LNG_PARAM, RADIUS_PARAM]) {
      params.delete(param);
    }
  }
}

/** Write the range's epoch bounds as the calendar dates they represent. */
function writeDateRange(params: URLSearchParams, range: [number | undefined, number | undefined] | undefined): void {
  const from = range ? epochToDateInput(range[0]) : '';
  const to = range ? epochToDateInput(range[1]) : '';

  if (from) params.set(FROM_PARAM, from);
  else params.delete(FROM_PARAM);
  if (to) params.set(TO_PARAM, to);
  else params.delete(TO_PARAM);
}

export function defaultSort(query: string): string {
  return query.trim() ? EVENTS_INDEX : NEWEST_FIRST_INDEX;
}

/** Whether the events index state carries any refinement. */
export function hasEventRefinements(state: EventIndexUiState | undefined): boolean {
  if (!state) return false;
  const lists = Object.values(state.refinementList ?? {});
  const menus = Object.values(state.numericMenu ?? {});
  const ranges = Object.values(state.range ?? {});
  return (
    lists.some((values) => values.length > 0) ||
    menus.some((value) => value !== '' && value !== ':') ||
    ranges.some((value) => value !== '' && value !== ':') ||
    state.geo !== undefined
  );
}

/**
 * Replace the date-range refinement of the events index state, resetting the
 * page so the narrowed results start over.
 */
export function withDateRange(
  state: EventIndexUiState,
  fromEpoch: number | undefined,
  toEpoch: number | undefined,
): EventIndexUiState {
  const range = { ...state.range };
  if (fromEpoch === undefined && toEpoch === undefined) {
    delete range[EVENT_ATTRIBUTES.startsAt];
  } else {
    range[EVENT_ATTRIBUTES.startsAt] = rangeString(fromEpoch, toEpoch);
  }
  const next: EventIndexUiState = { ...state, range };
  delete next.page;
  return next;
}

/** Drop every refinement from the events index state, keeping the query and sort. */
export function withoutRefinements(state: EventIndexUiState): EventIndexUiState {
  const next: EventIndexUiState = { ...state };
  delete next.refinementList;
  delete next.range;
  delete next.numericMenu;
  delete next.geo;
  delete next.page;
  return next;
}

export function searchStateFromUrl(url: URL): EventSearchUiState {
  const params = url.searchParams;
  const query = params.get(SEARCH_PARAM) ?? '';
  const sort = params.get(SORT_PARAM);
  const categories = params.getAll(CATEGORY_PARAM);
  const dateRange = readDateRange(params);
  const priceRange = readRange(params, PRICE_MIN_PARAM, PRICE_MAX_PARAM);
  const geo = readGeoRefinement(params);

  const refinementList: Record<string, string[]> = {};
  if (categories.length > 0) refinementList[EVENT_ATTRIBUTES.category] = categories;

  const range: Record<string, string> = {};
  if (dateRange) range[EVENT_ATTRIBUTES.startsAt] = rangeString(...dateRange);

  const numericMenu: Record<string, string> = {};
  const priceMenuValue = priceRange ? priceRangeToMenuValue(priceRange) : undefined;
  if (priceMenuValue) numericMenu[EVENT_ATTRIBUTES.ticketPrice] = priceMenuValue;

  const state: EventIndexUiState = {
    query,
    sortBy: sort && SORT_VALUES.has(sort) ? sort : defaultSort(query),
  };
  if (Object.keys(refinementList).length > 0) state.refinementList = refinementList;
  if (Object.keys(range).length > 0) state.range = range;
  if (Object.keys(numericMenu).length > 0) state.numericMenu = numericMenu;
  if (geo) state.geo = geo;

  return { [EVENTS_INDEX]: state };
}

export function searchStateToUrl(url: URL, uiState: EventSearchUiState): string {
  const next = new URL(url);
  const state = firstIndexState(uiState);
  const query = (state.query ?? '').trim();
  const sort = state.sortBy;
  const categories = state.refinementList?.[EVENT_ATTRIBUTES.category] ?? [];
  const dateRange = parseRange(state.range?.[EVENT_ATTRIBUTES.startsAt] ?? null);
  const priceRange = menuValueToPriceRange(state.numericMenu?.[EVENT_ATTRIBUTES.ticketPrice] ?? '');

  if (query) next.searchParams.set(SEARCH_PARAM, query);
  else next.searchParams.delete(SEARCH_PARAM);

  if (sort && sort !== defaultSort(query) && SORT_VALUES.has(sort)) next.searchParams.set(SORT_PARAM, sort);
  else next.searchParams.delete(SORT_PARAM);

  next.searchParams.delete(CATEGORY_PARAM);
  for (const category of categories) next.searchParams.append(CATEGORY_PARAM, category);

  writeGeoRefinement(next.searchParams, state.geo);
  writeDateRange(next.searchParams, dateRange);
  writeRange(next.searchParams, PRICE_MIN_PARAM, PRICE_MAX_PARAM, priceRange);

  return `${next.pathname}${next.search}${next.hash}`;
}

let stopListening: (() => void) | undefined;

/**
 * InstantSearch `routing` for `/events`: filters and sorting are shareable in
 * the address bar. Writes replace the current entry rather than pushing a new
 * one — search-as-you-type should not fill the history — and keep
 * react-router's `history.state` intact.
 */
export const searchRouting = {
  stateMapping: {
    stateToRoute(uiState: EventSearchUiState): EventSearchUiState {
      return uiState;
    },
    routeToState(routeState: EventSearchUiState): EventSearchUiState {
      const state = firstIndexState(routeState);
      return {
        [EVENTS_INDEX]: {
          ...state,
          sortBy: state.sortBy ?? defaultSort(state.query ?? ''),
        },
      };
    },
  },
  router: {
    onUpdate(callback: (routeState: EventSearchUiState) => void) {
      stopListening?.();

      const listener = () => callback(readUrl());
      window.addEventListener('popstate', listener);
      stopListening = () => window.removeEventListener('popstate', listener);
    },
    read: readUrl,
    write(routeState: EventSearchUiState) {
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

function readUrl(): EventSearchUiState {
  return searchStateFromUrl(new URL(window.location.href));
}

function toUrl(uiState: EventSearchUiState): string {
  return searchStateToUrl(new URL(window.location.href), uiState);
}
