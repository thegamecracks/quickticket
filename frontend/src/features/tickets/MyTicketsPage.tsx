import { Link } from 'react-router';
import { useGetTicketsInfinite } from '../../api';
import { LoadMoreButton } from '../../components/LoadMoreButton';
import PageLayout from '../../components/PageLayout';
import { useAuth } from '../../lib/auth';
import { PAGE_SIZE } from '../../lib/pagination';
import { usePageTitle } from '../../lib/usePageTitle';
import { isTicketPast } from './isTicketPast';
import TicketListItem from './TicketListItem';

export default function MyTicketsPage() {
  usePageTitle('My Tickets');
  const { user } = useAuth();

  // The tickets endpoint requires an ID filter, so the page is only queryable
  // once the signed-in user is known; it returns the caller's own tickets.
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isPending } = useGetTicketsInfinite(
    { limit: PAGE_SIZE, user_id: user?.id },
    {
      query: {
        enabled: user != null,
        initialPageParam: null as string | null,
        getNextPageParam: (lastPage) => lastPage.next,
      },
    },
  );

  const tickets = data?.pages.flatMap((page) => page.items);
  // Purchases arrive newest-first; the wallet splits them by whether the
  // event still lies ahead, keeping the arrival order inside each group.
  const upcoming = tickets?.filter((ticket) => !isTicketPast(ticket));
  const past = tickets?.filter(isTicketPast);

  return (
    <PageLayout title="My Tickets">
      {user && (
        <div className="space-y-8">
          {(isPending || tickets === undefined) && <MyTicketsSkeleton />}

          {upcoming && upcoming.length > 0 && (
            <section>
              <h2 className="mb-2 text-xl font-semibold">
                Upcoming <span className="text-base font-normal text-muted">{upcoming.length}</span>
              </h2>
              <ul className="list">
                {upcoming.map((ticket) => (
                  <li key={ticket.id}>
                    <TicketListItem ticket={ticket} />
                  </li>
                ))}
              </ul>
            </section>
          )}

          {past && past.length > 0 && (
            <section>
              <h2 className="mb-2 text-xl font-semibold">
                Past <span className="text-base font-normal text-muted">{past.length}</span>
              </h2>
              <ul className="list">
                {past.map((ticket) => (
                  <li key={ticket.id}>
                    <TicketListItem ticket={ticket} />
                  </li>
                ))}
              </ul>
            </section>
          )}

          {tickets && tickets.length === 0 && (
            <div className="py-8 text-center">
              <p className="text-muted">You have no tickets yet.</p>
              <Link to="/events" className="btn btn-primary mt-4">
                Browse events
              </Link>
            </div>
          )}

          {tickets && tickets.length > 0 && (
            <LoadMoreButton
              hasMore={hasNextPage}
              loading={isFetchingNextPage}
              onClick={() => void fetchNextPage()}
              endLabel="That's all your tickets"
            />
          )}
        </div>
      )}
    </PageLayout>
  );
}

/** Mirrors the wallet's two sections of ticket rows so the page keeps its
 * shape while the tickets load. */
function MyTicketsSkeleton() {
  return (
    <div className="space-y-8" aria-live="polite">
      <span className="sr-only">Loading your tickets...</span>
      <section>
        <TicketSectionHeaderSkeleton />
        <ul className="list" aria-hidden="true">
          <TicketRowSkeleton />
          <TicketRowSkeleton />
          <TicketRowSkeleton />
        </ul>
      </section>
      <section>
        <TicketSectionHeaderSkeleton />
        <ul className="list" aria-hidden="true">
          <TicketRowSkeleton past />
          <TicketRowSkeleton past />
        </ul>
      </section>
    </div>
  );
}

/** One of the "Upcoming"/"Past" headers with its muted count. */
function TicketSectionHeaderSkeleton() {
  return (
    <div className="mb-2 flex items-baseline gap-2" aria-hidden="true">
      <div className="skeleton h-7 w-28" />
      <div className="skeleton h-4 w-6" />
    </div>
  );
}

/** One ticket row: poster, three text lines, price, and the chevron. Past
 * rows reserve the small "Past" label that loads under the price. */
function TicketRowSkeleton({ past = false }: { past?: boolean }) {
  return (
    <li
      className="list-row w-full items-center gap-4 max-sm:grid-cols-[auto_1fr]! max-sm:grid-flow-row!"
      aria-hidden="true"
    >
      <figure className="h-20 w-32 shrink-0 max-sm:row-span-2 max-sm:self-center overflow-hidden rounded-lg bg-base-300">
        <div className="skeleton h-full w-full rounded-none" />
      </figure>
      <div className="list-col-grow min-w-0 max-sm:col-start-2 space-y-2 max-sm:space-y-1.5">
        <div className="skeleton h-5 w-48" />
        <div className="skeleton h-4 w-40" />
        <div className="skeleton h-4 w-28" />
      </div>
      <div className="flex items-center gap-3 self-center max-sm:col-start-2! max-sm:row-start-2! max-sm:justify-self-end">
        <div className="flex flex-col items-end gap-1">
          <div className="skeleton h-4 w-16" />
          {past && <div className="skeleton h-4 w-10" />}
        </div>
        <div className="skeleton size-5" />
      </div>
    </li>
  );
}
