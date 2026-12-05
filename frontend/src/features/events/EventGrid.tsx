import type { EventCardEvent } from '../../components/EventCard';
import EventCard from '../../components/EventCard';
import EventCardSkeleton from '../../components/EventCardSkeleton';
import { PAGE_SIZE } from '../../lib/pagination';

/** The event card grid, shared by the REST feed and the search results. */
export function EventGrid({ events }: { events: EventCardEvent[] }) {
  return (
    <ul className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
      {events.map((event) => (
        <li key={event.id} className="h-full">
          <EventCard event={event} />
        </li>
      ))}
    </ul>
  );
}

/** Loading placeholder for a whole page of cards. */
export function EventGridSkeleton() {
  return (
    <div aria-live="polite">
      <span className="sr-only">Loading events...</span>
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
        {Array.from({ length: PAGE_SIZE }, (_, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: identical static placeholders
          <EventCardSkeleton key={i} />
        ))}
      </div>
    </div>
  );
}
