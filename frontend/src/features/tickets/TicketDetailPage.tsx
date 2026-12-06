import axios from 'axios';
import { Navigate } from 'react-router';
import { useGetTicket } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonText } from '../../components/Skeleton';
import SkeletonImage from '../../components/SkeletonImage';
import { formatDateLongAndTimeShort } from '../../lib/general';
import { useEntityId } from '../../lib/useEntityId';

export default function TicketDetailPage() {
  const id = useEntityId();
  // The route is /myTickets/:id, so this only redirects on a malformed URL.
  if (!id) {
    return <Navigate to="/myTickets" replace />;
  }
  return <TicketDetailView ticketId={id} />;
}

function TicketDetailView({ ticketId }: { ticketId: string }) {
  const { data: ticket, isPending, isError, error, refetch } = useGetTicket({ ticketId });

  if (isPending) {
    return (
      <PageLayout title="Ticket" back={{ to: '/myTickets' }}>
        <SkeletonText lines={4} />
      </PageLayout>
    );
  }

  if (isError || !ticket) {
    // A 404 covers both a ticket that no longer exists and one the caller may
    // not see, which the API deliberately does not distinguish.
    const notFound = axios.isAxiosError(error) && error.response?.status === 404;
    const message = notFound
      ? 'This ticket does not exist, or you do not have access to it.'
      : 'Could not load this ticket.';

    return (
      <PageLayout title="Ticket" back={{ to: '/myTickets' }}>
        <p className="text-base-content/70">{message}</p>
        <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
          Try again
        </button>
      </PageLayout>
    );
  }

  return (
    <PageLayout title="Ticket" back={{ to: '/myTickets' }} className="h-full">
      <div className="flex h-100">
        <div className="mx-auto card card-border rounded-2xl bg-primary/20 shadow-md" key={ticket.id}>
          <figure className="px-10 pt-10">
            <SkeletonImage
              sources={[
                'https://api.qrserver.com/v1/create-qr-code/?data=https://www.youtube.com/watch?v=j5a0jTc9S10&size=150x150',
              ]}
              alt="Ticket"
              className="w-32 h-32 object-cover"
            />
          </figure>
          <div className="card-body items-center text-center">
            <h2 className="card-title text-xl">Ticket</h2>
            <h3 className="card-title text-lg mb-2">{ticket.event.display_name}</h3>
            <ul className="leading-8">
              <li>
                <span className="text-md font-bold">{formatDateLongAndTimeShort(ticket.event.starts_at)}</span>
              </li>
              <li>
                <span className="badge badge-success">
                  ${ticket.paid_cost.amount} {ticket.paid_cost.currency}
                </span>
              </li>
            </ul>
            <div className="card-actions"></div>
          </div>
        </div>
      </div>
    </PageLayout>
  );
}
