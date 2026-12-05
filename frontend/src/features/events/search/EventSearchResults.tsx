import { useInfiniteHits, useInstantSearch } from 'react-instantsearch';
import { LoadMoreButton } from '../../../components/LoadMoreButton';
import { EventGrid, EventGridSkeleton } from '../EventGrid';
import { getSearchApiErrorMessage } from './errors';
import type { EventSearchDocument } from './types';
import { toEventCardEvent } from './types';

/**
 * The hits list. Meilisearch answering with an error (an unprovisioned index,
 * a refused filter) is shown as-is; a search that never reached it renders the
 * skeleton, because `EventsPage` swaps the whole page for the REST feed.
 */
export default function EventSearchResults() {
  const { error, status } = useInstantSearch();
  const { items, isLastPage, showMore, results } = useInfiniteHits<EventSearchDocument>();

  const apiErrorMessage = error ? getSearchApiErrorMessage(error) : undefined;

  if (apiErrorMessage) {
    return (
      <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
        <p className="text-base-content/70">Search failed: {apiErrorMessage}</p>
      </div>
    );
  }

  // `results` is undefined until the first response arrives, so rendering the
  // hit list now would flash its empty state before any hits are known.
  if (!results) return <EventGridSkeleton />;

  if (items.length === 0) return <p className="text-base-content/70">No events found.</p>;

  return (
    <>
      <EventGrid events={items.map(toEventCardEvent)} />
      <div className="mt-8">
        <LoadMoreButton
          hasMore={!isLastPage}
          loading={status === 'loading'}
          onClick={showMore}
          endLabel="That's all the events"
        />
      </div>
    </>
  );
}
