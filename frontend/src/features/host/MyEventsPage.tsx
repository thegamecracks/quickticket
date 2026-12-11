import { useEffect } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useGetEventsInfinite, useProfileOrganizationMembers } from '../../api';
import EventCard from '../../components/EventCard';
import EventCardSkeleton from '../../components/EventCardSkeleton';
import PageLayout from '../../components/PageLayout';
import { Pagination } from '../../components/Pagination';
import { SkeletonButton } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { eventEditPath } from '../../lib/entityPaths';
import { isAdministrator } from '../../lib/organizations';
import { PAGE_SIZE, safePage } from '../../lib/pagination';
import { usePageTitle } from '../../lib/usePageTitle';

export default function MyEventsPage() {
  usePageTitle('My Events');
  const { user } = useAuth();

  const { data: members, isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null },
  });
  const orgId = members?.find(isAdministrator)?.organization_id;

  if (user === undefined || (user != null && membersPending)) {
    return (
      <PageLayout title="My Events">
        <MyEventsPageSkeleton />
      </PageLayout>
    );
  }

  if (!user) {
    return <PageLayout title="My Events">{null}</PageLayout>;
  }

  if (!orgId) {
    return (
      <PageLayout title="My Events">
        <div className="rounded-xl border border-base-300 bg-base-200 px-6 py-12 text-center">
          <h2 className="text-xl font-semibold">No Organization Yet</h2>
          <p className="mt-2 text-base-content/70">
            Creating your first event sets up an organization to host it under.
          </p>
          <Link to="/createEvent" className="btn btn-primary mt-5">
            Create an Event
          </Link>
        </div>
      </PageLayout>
    );
  }

  return <MyEventsList organizationId={orgId} />;
}

function MyEventsList({ organizationId }: { organizationId: string }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const search = searchParams.get('search') ?? '';

  const { data, fetchNextPage, hasNextPage, isFetching, isPending, isError, refetch } = useGetEventsInfinite(
    { limit: PAGE_SIZE, organization_id: organizationId },
    {
      query: {
        initialPageParam: null,
        getNextPageParam: (lastPage) => lastPage.next ?? undefined,
      },
    },
  );

  // Numbered pagination needs the whole list, so drain every page up front.
  useEffect(() => {
    if (hasNextPage && !isFetching && !isError) {
      void fetchNextPage();
    }
  }, [hasNextPage, isFetching, isError, fetchNextPage]);

  const handleSearch = (value: string) => {
    const nextParams = new URLSearchParams(searchParams);

    if (value) {
      nextParams.set('search', value);
    } else {
      nextParams.delete('search');
    }

    nextParams.delete('page');
    setSearchParams(nextParams, { replace: true });
  };

  const setPage = (nextPage: number) => {
    const nextParams = new URLSearchParams(searchParams);

    if (nextPage > 1) {
      nextParams.set('page', String(nextPage));
    } else {
      nextParams.delete('page');
    }

    setSearchParams(nextParams, { replace: true });
  };

  const searchInput = (
    <input
      type="text"
      placeholder="Search my events..."
      aria-label="Search my events"
      className="input input-bordered w-full"
      value={search}
      onChange={(e) => handleSearch(e.target.value)}
    />
  );

  const createAction = (
    <div className="flex justify-end">
      <Link to="/createEvent" className="btn btn-primary">
        + Create Event
      </Link>
    </div>
  );

  if (isPending) {
    return (
      <PageLayout title="My Events">
        <div className="space-y-6">
          {createAction}
          {searchInput}
          <div aria-live="polite">
            <span className="sr-only">Loading your events...</span>
            <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
              {Array.from({ length: PAGE_SIZE }, (_, i) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: identical static placeholders
                <EventCardSkeleton key={i} withEdit />
              ))}
            </div>
          </div>
        </div>
      </PageLayout>
    );
  }

  if (isError || !data) {
    return (
      <PageLayout title="My Events">
        <div className="space-y-6">
          {createAction}
          <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
            <p className="text-base-content/70">Failed to load your events.</p>
            <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
              Try again
            </button>
          </div>
        </div>
      </PageLayout>
    );
  }

  const events = data.pages.flatMap((page) => page.items);
  const searchText = search.trim().toLowerCase();
  const filteredEvents = events.filter(
    (event) =>
      event.display_name.toLowerCase().includes(searchText) || event.description.toLowerCase().includes(searchText),
  );

  const totalPages = Math.ceil(filteredEvents.length / PAGE_SIZE);
  const rawPage = Number(searchParams.get('page') ?? '1');
  const page = safePage(Number.isFinite(rawPage) ? rawPage : 1, totalPages);
  const paginatedEvents = filteredEvents.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  return (
    <PageLayout title="My Events">
      <div className="space-y-6">
        {createAction}
        {searchInput}

        {events.length === 0 && !searchText ? (
          <div className="rounded-xl border border-base-300 bg-base-200 px-6 py-12 text-center">
            <h2 className="text-xl font-semibold">No Events Yet</h2>
            <p className="mt-2 text-base-content/70">You haven't created any events yet.</p>
            <Link to="/createEvent" className="btn btn-primary mt-5">
              Create Your First Event
            </Link>
          </div>
        ) : filteredEvents.length === 0 ? (
          <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
            <p className="text-base-content/70">No matching events found.</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
            {paginatedEvents.map((event) => (
              <EventCard key={event.id} event={event} editHref={eventEditPath(event)} />
            ))}
          </div>
        )}

        <Pagination currentPage={page} totalPages={totalPages} onChangePage={setPage} />
      </div>
    </PageLayout>
  );
}

/** Mirrors the page's own loading state (create button, search, card grid)
 * so the auth and data loading phases look the same. */
function MyEventsPageSkeleton() {
  return (
    <div className="space-y-6" aria-live="polite">
      <span className="sr-only">Loading your events...</span>
      <div className="flex justify-end" aria-hidden="true">
        <SkeletonButton width="w-36" />
      </div>
      <div className="skeleton h-10 w-full rounded-field" aria-hidden="true" />
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3" aria-hidden="true">
        {Array.from({ length: PAGE_SIZE }, (_, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: identical static placeholders
          <EventCardSkeleton key={i} withEdit />
        ))}
      </div>
    </div>
  );
}
