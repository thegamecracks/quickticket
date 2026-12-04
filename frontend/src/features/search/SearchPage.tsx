import { InstantSearch, SearchBox, useHits, useInstantSearch } from 'react-instantsearch';
import type { Money } from '../../api/model';
import EventCard, { type EventCardEvent } from '../../components/EventCard';
import EventCardSkeleton from '../../components/EventCardSkeleton';
import PageLayout from '../../components/PageLayout';
import { formatApiError } from '../../lib/apiErrors';
import { PAGE_SIZE } from '../../lib/pagination';
import { useSearchClient } from '../../lib/search';

/**
 * The subset of an `events` index document the results list needs. Unlike
 * `EventRead`, timestamps are epoch seconds and `venue` is a slim embedded
 * object (see `EventDocument` in backend/src/quickticket/search/documents.py).
 */
type EventSearchDocument = {
  id: string;
  display_name: string;
  starts_at: number;
  ends_at: number;
  ticket_price: Money;
  max_attendees: number;
  venue: { display_name: string };
};

type EventSearchHit = EventSearchDocument & { objectID: string };

function toEventCardEvent(hit: EventSearchHit): EventCardEvent {
  return {
    id: hit.id,
    display_name: hit.display_name,
    starts_at: new Date(hit.starts_at * 1000).toISOString(),
    ends_at: new Date(hit.ends_at * 1000).toISOString(),
    ticket_price: hit.ticket_price,
    max_attendees: hit.max_attendees,
    venue: hit.venue,
  };
}

function SearchSkeleton() {
  return (
    <div aria-live="polite">
      <span className="sr-only">Loading events...</span>
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
        {Array.from({ length: PAGE_SIZE }, (_, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: identical static placeholders
          <EventCardSkeleton key={i} />
        ))}
      </div>
    </div>
  );
}

function SearchResults() {
  const { error } = useInstantSearch();
  const { hits, results } = useHits<EventSearchDocument>();

  if (error) {
    return (
      <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
        <p className="text-base-content/70">Search failed: {error.message}</p>
      </div>
    );
  }

  // `results` is undefined until the first response arrives, so rendering the
  // hit list now would flash its empty state before any hits are known.
  if (!results) return <SearchSkeleton />;

  if (hits.length === 0) return <p className="text-base-content/70">No events found.</p>;

  return (
    <ol className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
      {hits.map((hit) => (
        <li key={hit.objectID} className="h-full">
          <EventCard event={toEventCardEvent(hit)} />
        </li>
      ))}
    </ol>
  );
}

/**
 * Manual test page for the InstantSearch + Meilisearch integration: type a
 * query, get event cards, click through to the event detail page. Not linked
 * from the nav; reach it at /search.
 */
export default function SearchPage() {
  const { searchClient, isPending, isError, error } = useSearchClient();

  return (
    <PageLayout title="Search">
      {isPending ? (
        <SearchSkeleton />
      ) : isError || !searchClient ? (
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">{formatApiError(error, 'Search is unavailable.')}</p>
        </div>
      ) : (
        <InstantSearch indexName="events" searchClient={searchClient}>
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
          <SearchResults />
        </InstantSearch>
      )}
    </PageLayout>
  );
}
