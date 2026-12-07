import type { TicketRead } from '../../api/model';
import { isEventPast } from '../../lib/isEventPast';

/** True once the event is over, so the ticket belongs to the past. */
export const isTicketPast = (ticket: TicketRead) => isEventPast(ticket.event);
