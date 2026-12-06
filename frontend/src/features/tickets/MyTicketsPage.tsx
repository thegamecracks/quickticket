import { Link } from 'react-router';
import { useGetTicketsInfinite } from '../../api';
import { LoadMoreButton } from '../../components/LoadMoreButton';
import PageLayout from '../../components/PageLayout';
import { SkeletonRows } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { ticketPath } from '../../lib/entityPaths';
import { calcDateLongTimeMediumRange } from '../../lib/general';
import { PAGE_SIZE } from '../../lib/pagination';
import { isTicketPast } from './isTicketPast';
import TicketListItem from './TicketListItem';

export default function MyTicketsPage() {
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

  const goToTicketDetail = (id: string) => {
    navigate(ticketPath(id));
  };

  return (
    <PageLayout title="My Tickets">
      {user && (
        <div className="space-y-8">
          {(isPending || tickets === undefined) && <SkeletonRows rows={4} />}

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
