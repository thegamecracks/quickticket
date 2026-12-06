import { useNavigate } from 'react-router';
import { useGetTicketsInfinite } from '../../api';
import { LoadMoreButton } from '../../components/LoadMoreButton';
import PageLayout from '../../components/PageLayout';
import { SkeletonRows } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { ticketPath } from '../../lib/entityPaths';
import { calcDateLongTimeMediumRange } from '../../lib/general';
import { PAGE_SIZE } from '../../lib/pagination';

export default function MyTicketsPage() {
  const { user } = useAuth();
  const navigate = useNavigate();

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

  const goToTicketDetail = (id: string) => {
    navigate(ticketPath(id));
  };

  return (
    <PageLayout title="My Tickets">
      {user && (
        <div className="space-y-6">
          {(isPending || tickets === undefined) && <SkeletonRows rows={4} />}

          {tickets && tickets.length > 0 && (
            <ul className="list mx-auto space-y-2">
              {tickets.map((ticket) => (
                <li key={ticket.id}>
                  <button
                    type="button"
                    className="list-row w-full cursor-pointer items-center rounded-2xl bg-primary/10 text-left shadow-md transition-colors duration-300 hover:bg-primary/20"
                    onClick={() => goToTicketDetail(ticket.id)}
                  >
                    <div className="text-xl align-middle">
                      <span className="text-secondary">Ticket</span>
                    </div>
                    <div>{ticket.event.display_name}</div>
                    <div>{calcDateLongTimeMediumRange(ticket.event.starts_at, ticket.event.ends_at)}</div>
                  </button>
                </li>
              ))}
            </ul>
          )}

          {tickets && tickets.length === 0 && <p className="text-base-content/70">You have no tickets yet.</p>}

          {tickets && (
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
