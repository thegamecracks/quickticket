import { ChevronRightIcon } from '@heroicons/react/24/solid';
import { useNavigate } from 'react-router';
import type { TicketRead } from '../../api/model';
import SkeletonImage from '../../components/SkeletonImage';
import { ticketPath } from '../../lib/entityPaths';
import { calcTimeMediumRange, formatDateLong, formatMoney } from '../../lib/general';
import { EVENT_PLACEHOLDER, thumbnailUrl } from '../../lib/images';
import { isTicketPast } from './isTicketPast';

/** One ticket in the My Tickets list — the event poster with what you paid. */
export default function TicketListItem({ ticket }: { ticket: TicketRead }) {
  const navigate = useNavigate();

  const goToTicketDetail = () => {
    navigate(ticketPath(ticket.id));
  };

  return (
    <button
      type="button"
      className="list-row w-full cursor-pointer items-center gap-4 text-left transition-colors hover:bg-base-content/5 focus-visible:bg-base-content/5 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary max-sm:grid-cols-[auto_1fr]! max-sm:grid-flow-row!"
      onClick={goToTicketDetail}
    >
      <figure className="h-20 w-32 shrink-0 max-sm:row-span-2 max-sm:self-center overflow-hidden rounded-lg bg-base-300">
        <SkeletonImage
          sources={[thumbnailUrl('events', ticket.event.id), EVENT_PLACEHOLDER]}
          alt={ticket.event.display_name}
          className="h-full w-full object-cover"
        />
      </figure>
      <div className="list-col-grow min-w-0 max-sm:col-start-2">
        <div className="font-bold">{ticket.event.display_name}</div>
        <div>{formatDateLong(ticket.event.starts_at)}</div>
        <div>{calcTimeMediumRange(ticket.event.starts_at, ticket.event.ends_at)}</div>
      </div>
      <div className="flex items-center gap-3 self-center max-sm:col-start-2! max-sm:row-start-2! max-sm:justify-self-end">
        <div className="flex flex-col items-end">
          <span className="font-medium tabular-nums">{formatMoney(ticket.paid_cost)}</span>
          {isTicketPast(ticket) && <span className="text-sm text-muted">Past</span>}
        </div>
        <ChevronRightIcon className="size-5 text-base-content/50" aria-hidden="true" />
      </div>
    </button>
  );
}
