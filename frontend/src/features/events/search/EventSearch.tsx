import type { InstantMeiliSearchInstance } from '@meilisearch/instant-meilisearch';
import { useEffect } from 'react';
import { Configure, InstantSearch, SearchBox, useInstantSearch, useSearchBox, useSortBy } from 'react-instantsearch';
import { PAGE_SIZE } from '../../../lib/pagination';
import EventSearchResults from './EventSearchResults';
import { getSearchApiErrorMessage } from './errors';
import { searchRouting } from './routing';
import { EVENTS_INDEX, NEWEST_FIRST_INDEX } from './types';

/** The index names are the only sort values the adapter understands. */
const SORT_OPTIONS = [
  { label: 'Relevance', value: EVENTS_INDEX },
  { label: 'Newest first', value: NEWEST_FIRST_INDEX },
];

/**
 * Keeps the ordering in step with the query: newest first while the box is
 * empty, relevance once there is something to rank. Sorting means switching
 * index names, so this is the headless `useSortBy` widget rather than a
 * `sortBy` search parameter.
 */
function SearchOrdering() {
  const { query } = useSearchBox();
  const { currentRefinement, refine } = useSortBy({ items: SORT_OPTIONS });

  useEffect(() => {
    const target = query.trim() ? EVENTS_INDEX : NEWEST_FIRST_INDEX;
    if (currentRefinement !== target) refine(target);
  }, [query, currentRefinement, refine]);

  return null;
}

/**
 * Reports a search that failed without Meilisearch ever answering, which is
 * what `EventsPage` falls back to the REST feed for. Errors Meilisearch did
 * answer with are left to the results list, which shows them.
 */
function SearchErrorWatcher({ onUnavailable }: { onUnavailable: () => void }) {
  const { error } = useInstantSearch();

  useEffect(() => {
    if (error && !getSearchApiErrorMessage(error)) onUnavailable();
  }, [error, onUnavailable]);

  return null;
}

type EventSearchProps = {
  searchClient: InstantMeiliSearchInstance;
  /** Called when a search fails because Meilisearch is unreachable. */
  onUnavailable: () => void;
};

/**
 * The search half of the events page: query, ordering, and results, all
 * talking to Meilisearch directly. Mount it only once `useSearchClient()`
 * has a client.
 */
export default function EventSearch({ searchClient, onUnavailable }: EventSearchProps) {
  return (
    <InstantSearch indexName={EVENTS_INDEX} searchClient={searchClient} routing={searchRouting}>
      <SearchErrorWatcher onUnavailable={onUnavailable} />
      <SearchOrdering />
      <Configure hitsPerPage={PAGE_SIZE} />
      <SearchBox
        placeholder="Search events..."
        classNames={{
          root: 'mb-8',
          form: 'flex w-full gap-2',
          // Hide WebKit's native clear button so only the widget's reset shows.
          input: 'input input-bordered w-full [&::-webkit-search-cancel-button]:appearance-none',
          submit: 'btn btn-primary btn-square',
          reset: 'btn btn-ghost btn-square',
          submitIcon: 'size-4',
          resetIcon: 'size-4',
          loadingIndicator: 'flex items-center px-2',
        }}
      />
      <EventSearchResults />
    </InstantSearch>
  );
}
