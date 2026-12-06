import type { TicketRead } from '../../api/model';

/** True once the event is over, so the ticket belongs to the past. */
export const isTicketPast = (ticket: TicketRead) => new Date(ticket.event.ends_at).getTime() < Date.now();
