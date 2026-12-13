import { Link, useNavigate } from 'react-router';
import type { EventRead } from '../api/model';
import { eventPath } from '../lib/entityPaths';
import { formatEventWhen, formatMoney } from '../lib/general';
import { EVENT_PLACEHOLDER, thumbnailUrl } from '../lib/images';
import { isEventPast } from '../lib/isEventPast';
import SkeletonImage from './SkeletonImage';

/**
 * The fields the card reads, narrower than `EventRead` so a search hit's slim
 * embedded venue can drive the same card.
 */
export type EventCardEvent = Pick<
  EventRead,
  'id' | 'display_name' | 'category' | 'starts_at' | 'ends_at' | 'ticket_price' | 'max_attendees'
> & {
  venue: Pick<EventRead['venue'], 'display_name'>;
};

type EventCardProps = {
  event: EventCardEvent;
  /** When set (e.g. on the organizer's own listings), shows an Edit link. */
  editHref?: string;
};

export default function EventCard({ event, editHref }: EventCardProps) {
  const navigate = useNavigate();
  const when = formatEventWhen(event.starts_at, event.ends_at);

  const handleViewEvent = () => {
    navigate(eventPath(event));
  };

  return (
    <div className="card h-full flex flex-col overflow-hidden border border-base-300 bg-base-200 shadow-sm">
      {/* Event image */}
      <figure>
        <SkeletonImage
          sources={[thumbnailUrl('events', event.id), EVENT_PLACEHOLDER]}
          alt={event.display_name}
          className="h-48 w-full object-cover"
        />
      </figure>

      <div className="card-body flex flex-1 flex-col">
        {/* Event name, capped at two lines so every card's body line up */}
        <h2 className="card-title line-clamp-2 min-h-14">{event.display_name}</h2>

        <ul className="space-y-1">
          {/* Event information */}
          <li className="flex items-center gap-2">
            {when.date}
            {isEventPast(event) && <span className="badge badge-neutral">Ended</span>}
          </li>
          <li>{when.time}</li>
          <li className="line-clamp-1">{event.venue.display_name}</li>
        </ul>

        {/* Price, category, and availability — pinned to the bottom of the card */}
        <div className="mt-auto flex items-center justify-between gap-2 pt-4">
          <div className="flex min-w-0 items-center gap-2">
            {/* TODO: show sold-out once EventRead carries tickets_sold */}
            <span className="badge badge-primary shrink-0">{formatMoney(event.ticket_price)}</span>
            {event.category && <span className="badge badge-ghost min-w-0 max-w-full truncate">{event.category}</span>}
          </div>
          <div className="card-actions justify-end">
            {editHref && !isEventPast(event) && (
              <Link to={editHref} className="btn btn-outline btn-primary">
                Edit
              </Link>
            )}
            <button type="button" className="btn btn-primary" onClick={() => handleViewEvent()}>
              View Event
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
