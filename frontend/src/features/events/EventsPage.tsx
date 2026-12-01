import { useEffect } from 'react';
import { useSearchParams } from 'react-router';
import { useGetEventsInfinite } from '../../api';
import EventCard from '../../components/EventCard';
import EventCardSkeleton from '../../components/EventCardSkeleton';
import { LoadMoreButton } from '../../components/LoadMoreButton';
import PageLayout from '../../components/PageLayout';
import { PAGE_SIZE } from '../../lib/pagination';

export default function EventsPage() {
  const [searchParams, setSearchParams] = useSearchParams();

  const search = searchParams.get('search') ?? '';

  // Keyset pagination: pages can only be fetched forward (src/lib/pagination.ts).
  const { data, fetchNextPage, hasNextPage, isFetching, isFetchingNextPage, isPending, isError, refetch } =
    useGetEventsInfinite(
      { limit: PAGE_SIZE },
      {
        query: {
          initialPageParam: null,
          getNextPageParam: (lastPage) => lastPage.next ?? undefined,
        },
      },
    );

  // TODO: move search server-side once GET /events accepts a `search` param.
  useEffect(() => {
    if (search.trim() && hasNextPage && !isFetching && !isError) {
      void fetchNextPage();
    }
  }, [search, hasNextPage, isFetching, isError, fetchNextPage]);

  const handleSearch = (value: string) => {
    const nextParams = new URLSearchParams(searchParams);

    if (value) {
      nextParams.set('search', value);
    } else {
      nextParams.delete('search');
    }

    setSearchParams(nextParams, { replace: true });
  };

  const events = data?.pages.flatMap((page) => page.items);
  const searchText = search.trim().toLowerCase();
  const filteredEvents = events?.filter(
    (event) =>
      event.display_name.toLowerCase().includes(searchText) || event.description.toLowerCase().includes(searchText),
  );
  const isSearching = Boolean(searchText);

  const searchInput = (
    <div className="mb-8 flex flex-col gap-4 sm:flex-row">
      <input
        type="text"
        placeholder="Search events..."
        aria-label="Search events"
        className="input input-bordered w-full"
        value={search}
        onChange={(e) => handleSearch(e.target.value)}
      />
    </div>
  );

  if (isPending) {
    return (
      <PageLayout title="Events">
        {searchInput}
        <div aria-live="polite">
          <span className="sr-only">Loading events...</span>
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
            {Array.from({ length: PAGE_SIZE }, (_, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: identical static placeholders
              <EventCardSkeleton key={i} />
            ))}
          </div>
        </div>
      </PageLayout>
    );
  }

  if (isError || !filteredEvents) {
    return (
      <PageLayout title="Events">
        {searchInput}
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">Failed to load events.</p>
          <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
            Try again
          </button>
        </div>
      </PageLayout>
    );
  }

  return (
    <PageLayout title="Events">
      {searchInput}

      {filteredEvents.length === 0 ? (
        <p className="text-base-content/70">No events found.</p>
      ) : (
        <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
          {filteredEvents.map((event) => (
            <EventCard key={event.id} event={event} />
          ))}
        </div>
      )}

      {!isSearching && (
        <div className="mt-8">
          <LoadMoreButton
            hasMore={hasNextPage}
            loading={isFetchingNextPage}
            onClick={() => void fetchNextPage()}
            endLabel={filteredEvents.length > 0 ? "That's all the events" : undefined}
          />
        </div>
      )}
    </PageLayout>
  );
}
