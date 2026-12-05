import { useGetEventsInfinite } from '../../api';
import { LoadMoreButton } from '../../components/LoadMoreButton';
import { PAGE_SIZE } from '../../lib/pagination';
import { EventGrid, EventGridSkeleton } from './EventGrid';

/**
 * The REST-backed event list, shown when Meilisearch is unavailable. It has no
 * search of its own: `GET /events` does not accept a query, so the fallback is
 * plain keyset pagination.
 */
export default function EventFeed() {
  // Keyset pagination: pages can only be fetched forward (src/lib/pagination.ts).
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isPending, isError, refetch } = useGetEventsInfinite(
    { limit: PAGE_SIZE },
    {
      query: {
        initialPageParam: null,
        getNextPageParam: (lastPage) => lastPage.next ?? undefined,
      },
    },
  );

  if (isPending) return <EventGridSkeleton />;

  if (isError || !data) {
    return (
      <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
        <p className="text-base-content/70">Failed to load events.</p>
        <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
          Try again
        </button>
      </div>
    );
  }

  const events = data.pages.flatMap((page) => page.items);

  if (events.length === 0) return <p className="text-base-content/70">No events found.</p>;

  return (
    <>
      <EventGrid events={events} />
      <div className="mt-8">
        <LoadMoreButton
          hasMore={hasNextPage}
          loading={isFetchingNextPage}
          onClick={() => void fetchNextPage()}
          endLabel="That's all the events"
        />
      </div>
    </>
  );
}
