import type { EventCreate, EventUpdate } from '../../api/model';

/** The raw input values `EventForm` holds, before they become an API body. */
export interface EventFormValues {
  displayName: string;
  description: string;
  category: string;
  otherCategory: string;
  /** A `datetime-local` value, i.e. local time without a timezone. */
  startsAt: string;
  endsAt: string;
  ticketPrice: string;
  isFree: boolean;
  maxAttendees: string;
}

/** A create body: every field the form collects, dates included. */
export type EventPayload = Omit<EventCreate, 'venue_id'>;

/** Builds a create body, or the parts of an update that are never locked. */
export function buildEventPayload(values: EventFormValues): EventPayload {
  return {
    display_name: values.displayName.trim(),
    description: values.description,
    category: values.category === 'Other' ? values.otherCategory.trim() : values.category,
    starts_at: new Date(values.startsAt).toISOString(),
    ends_at: new Date(values.endsAt).toISOString(),
    ticket_price: {
      amount: values.isFree ? 0 : Math.round(Number(values.ticketPrice) * 100),
      currency: 'CAD',
    },
    max_attendees: Number(values.maxAttendees),
  };
}

/**
 * Builds a PATCH body. Dates are omitted once the event has started: the
 * backend rejects any update that sets them after `starts_at` has passed, and
 * the form disables those inputs anyway, so sending them only breaks the save.
 */
export function buildEventUpdate(values: EventFormValues, datesLocked: boolean): EventUpdate {
  const update: EventUpdate = buildEventPayload(values);
  if (!datesLocked) return update;

  delete update.starts_at;
  delete update.ends_at;
  return update;
}
