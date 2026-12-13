import type { Money } from '../../../api/model';
import type { EventCardEvent } from '../../../components/EventCard';

/** The Meilisearch index of events (backend/src/quickticket/search). */
export const EVENTS_INDEX = 'events';

/**
 * The `events` index sorted newest first. Ordering is the only way to sort
 * through `@meilisearch/instant-meilisearch`: it ignores Algolia's `sortBy`
 * search parameter and reads the `attribute:direction` suffix of the index
 * name instead.
 */
export const NEWEST_FIRST_INDEX = `${EVENTS_INDEX}:created_at:desc`;
export const STARTS_SOONEST_INDEX = `${EVENTS_INDEX}:starts_at:asc`;
export const PRICE_LOW_TO_HIGH_INDEX = `${EVENTS_INDEX}:ticket_price.amount:asc`;
export const PRICE_HIGH_TO_LOW_INDEX = `${EVENTS_INDEX}:ticket_price.amount:desc`;

export const SORT_OPTIONS: { label: string; value: string }[] = [
  { label: 'Relevance', value: EVENTS_INDEX },
  { label: 'Newest first', value: NEWEST_FIRST_INDEX },
  { label: 'Starts soonest', value: STARTS_SOONEST_INDEX },
  { label: 'Price: low to high', value: PRICE_LOW_TO_HIGH_INDEX },
  { label: 'Price: high to low', value: PRICE_HIGH_TO_LOW_INDEX },
];

/** The document paths the event search refines and ranges on. */
export const EVENT_ATTRIBUTES = {
  category: 'category',
  startsAt: 'starts_at',
  ticketPrice: 'ticket_price.amount',
} as const;

/**
 * The subset of an `events` index document the results list needs. Unlike
 * `EventRead`, timestamps are epoch seconds and `venue` is a slim embedded
 * object (see `EventDocument` in backend/src/quickticket/search/documents.py).
 */
export type EventSearchDocument = {
  id: string;
  display_name: string;
  category: string;
  starts_at: number;
  ends_at: number;
  ticket_price: Money;
  max_attendees: number;
  venue: { display_name: string };
};

export type EventSearchHit = EventSearchDocument & { objectID: string };

/** Adapt a hit to the card, which expects API-shaped ISO timestamps. */
export function toEventCardEvent(hit: EventSearchHit): EventCardEvent {
  return {
    id: hit.id,
    display_name: hit.display_name,
    category: hit.category,
    starts_at: new Date(hit.starts_at * 1000).toISOString(),
    ends_at: new Date(hit.ends_at * 1000).toISOString(),
    ticket_price: hit.ticket_price,
    max_attendees: hit.max_attendees,
    venue: hit.venue,
  };
}
