import { useState } from 'react';
import {
  useInstantSearch,
  useNumericMenu,
  useRange,
  useRefinementList,
  useSearchBox,
  useSortBy,
} from 'react-instantsearch';
import {
  dateInputToEpoch,
  endDateInputToEpoch,
  epochToDateInput,
  mergeSelectedFacetValues,
  PRICE_TIERS,
} from './filters';
import { type EventSearchUiState, hasEventRefinements, withDateRange, withoutRefinements } from './routing';
import { EVENT_ATTRIBUTES, EVENTS_INDEX, NEWEST_FIRST_INDEX, SORT_OPTIONS } from './types';

function CategoryFilter() {
  const { uiState } = useInstantSearch<EventSearchUiState>();
  const selected = uiState[EVENTS_INDEX]?.refinementList?.[EVENT_ATTRIBUTES.category] ?? [];
  const { items, refine } = useRefinementList({
    attribute: EVENT_ATTRIBUTES.category,
    operator: 'or',
    limit: 100,
  });
  const options = mergeSelectedFacetValues(items, selected);

  return (
    <fieldset>
      <legend className="mb-3 text-sm font-semibold">Categories</legend>
      <div className="space-y-2">
        {options.map((category) => (
          <label key={category.value} className="flex cursor-pointer items-center gap-3 text-sm">
            <input
              type="checkbox"
              className="checkbox checkbox-sm"
              checked={category.isRefined}
              onChange={() => refine(category.value)}
            />
            <span>{category.label}</span>
            {category.count > 0 && <span className="ml-auto text-xs text-muted">{category.count}</span>}
          </label>
        ))}
        {options.length === 0 && <p className="text-xs text-muted">No categories yet.</p>}
      </div>
    </fieldset>
  );
}

type VenueLocationFilterProps = {
  query: string;
  setQuery: (value: string) => void;
};

function VenueLocationFilter({ query, setQuery }: VenueLocationFilterProps) {
  const { uiState } = useInstantSearch<EventSearchUiState>();
  const { items, refine, searchForItems } = useRefinementList({
    attribute: EVENT_ATTRIBUTES.venueLocation,
    operator: 'or',
    limit: 10,
  });
  const selected = uiState[EVENTS_INDEX]?.refinementList?.[EVENT_ATTRIBUTES.venueLocation] ?? [];

  const updateQuery = (value: string) => {
    setQuery(value);
    searchForItems(value);
  };

  return (
    <fieldset>
      <legend className="mb-3 text-sm font-semibold">Venue location</legend>
      <input
        type="search"
        className="input input-bordered w-full"
        placeholder="Search venue locations or cities"
        value={query}
        onChange={(event) => updateQuery(event.target.value)}
        onFocus={() => searchForItems(query)}
      />
      {selected.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-2">
          {selected.map((location) => (
            <button
              key={location}
              type="button"
              className="badge badge-primary gap-1"
              onClick={() => refine(location)}
              aria-label={`Remove ${location} venue location filter`}
            >
              {location}
              <span aria-hidden="true">x</span>
            </button>
          ))}
        </div>
      )}
      {query.trim() && items.length > 0 && (
        <fieldset className="mt-2 space-y-1">
          <legend className="sr-only">Location suggestions</legend>
          {items.map((item) => (
            <button
              key={item.value}
              type="button"
              className={`btn btn-ghost btn-sm w-full justify-between ${item.isRefined ? 'btn-active' : ''}`}
              onClick={() => {
                refine(item.value);
                setQuery(item.value);
              }}
            >
              <span>{item.label}</span>
              <span className="text-xs text-muted">{item.count}</span>
            </button>
          ))}
        </fieldset>
      )}
    </fieldset>
  );
}

type DateRangeFilterProps = {
  error: string;
  setError: (value: string) => void;
};

/**
 * The date range. Refinements are written straight into the uiState instead of
 * the Range connector's `refine`, which validates the requested bounds against
 * the current results' facet stats and silently drops a range beyond them: a
 * `To` date after the newest visible event would never apply. `useRange` stays
 * mounted to turn that uiState into filters and to report the current bounds.
 */
function DateRangeFilter({ error, setError }: DateRangeFilterProps) {
  const { start } = useRange({ attribute: EVENT_ATTRIBUTES.startsAt });
  const { setIndexUiState } = useInstantSearch<EventSearchUiState>();
  const from = epochToDateInput(start[0]);
  const to = epochToDateInput(start[1]);

  const updateRange = (nextFrom: string, nextTo: string) => {
    const fromEpoch = nextFrom ? dateInputToEpoch(nextFrom) : undefined;
    const toEpoch = nextTo ? endDateInputToEpoch(nextTo) : undefined;

    if ((nextFrom && fromEpoch === undefined) || (nextTo && toEpoch === undefined)) {
      setError('Enter valid dates.');
      return;
    }

    if (fromEpoch !== undefined && toEpoch !== undefined && fromEpoch > toEpoch) {
      setError('Start date must be on or before the end date.');
      return;
    }

    setError('');
    setIndexUiState((indexState) => withDateRange(indexState, fromEpoch, toEpoch));
  };

  return (
    <fieldset>
      <legend className="mb-3 text-sm font-semibold">Date Range</legend>
      <div className="grid grid-cols-2 gap-2">
        <label className="text-xs text-muted">
          From
          <input
            type="date"
            className="input input-bordered mt-1 w-full"
            value={from}
            onChange={(event) => {
              updateRange(event.target.value, to);
            }}
            aria-invalid={Boolean(error)}
          />
        </label>
        <label className="text-xs text-muted">
          To
          <input
            type="date"
            className="input input-bordered mt-1 w-full"
            value={to}
            onChange={(event) => {
              updateRange(from, event.target.value);
            }}
            aria-invalid={Boolean(error)}
          />
        </label>
      </div>
      {error && <p className="mt-2 text-xs text-error">{error}</p>}
    </fieldset>
  );
}

/**
 * The price tiers. `useNumericMenu` is built for fixed ranges: it refines with
 * the tier's own bounds instead of validating them against facet statistics
 * (which made every tier above the current results' top price a no-op), and it
 * reports `isRefined` from the actual refinements, so the selected radio stays
 * checked.
 */
function PriceTierFilter() {
  const { items, refine } = useNumericMenu({
    attribute: EVENT_ATTRIBUTES.ticketPrice,
    items: PRICE_TIERS.map(({ label, min, max }) => ({ label, start: min, end: max })),
  });

  return (
    <fieldset>
      <legend className="mb-3 text-sm font-semibold">Price Tier</legend>
      <div className="space-y-2">
        {items.map((item) => (
          <label key={item.label} className="flex cursor-pointer items-center gap-3 text-sm">
            <input
              type="radio"
              name="price-tier"
              className="radio radio-sm"
              checked={item.isRefined}
              onChange={() => refine(item.value)}
            />
            {item.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export default function EventFilters() {
  const [venueQuery, setVenueQuery] = useState('');
  const [dateError, setDateError] = useState('');
  const { uiState, setIndexUiState } = useInstantSearch<EventSearchUiState>();
  const { clear } = useSearchBox();
  const { refine: refineSort } = useSortBy({ items: SORT_OPTIONS });
  const query = uiState[EVENTS_INDEX]?.query ?? '';
  const sort = uiState[EVENTS_INDEX]?.sortBy;

  const reset = () => {
    clear();
    setIndexUiState(withoutRefinements);
    refineSort(NEWEST_FIRST_INDEX);
    setVenueQuery('');
    setDateError('');
  };

  return (
    <div className="rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm">
      <div className="mb-5 flex items-center justify-between">
        <h2 className="text-lg font-semibold">Filters</h2>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={!hasEventRefinements(uiState[EVENTS_INDEX]) && !query.trim() && sort === NEWEST_FIRST_INDEX}
          onClick={reset}
        >
          Reset
        </button>
      </div>
      <div className="space-y-6">
        <DateRangeFilter error={dateError} setError={setDateError} />
        <VenueLocationFilter query={venueQuery} setQuery={setVenueQuery} />
        <PriceTierFilter />
        <CategoryFilter />
      </div>
    </div>
  );
}
