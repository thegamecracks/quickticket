/**
 * True once the event's end time has passed, so the event is over.
 *
 * The single definition of "past" for events: tickets, venue pages, and event
 * cards all key off `ends_at`, so an event running right now is not past yet.
 */
export const isEventPast = (event: { ends_at: string }) => new Date(event.ends_at).getTime() < Date.now();
