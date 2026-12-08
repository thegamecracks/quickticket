import type { TicketRead } from '../../api/model';
import { type EventPhase, eventPhase } from '../../lib/events';

export type CheckInState = { state: 'checked-in'; checkedInAt: string } | { state: EventPhase };

/**
 * What the ticket page should show about check-in: the arrival record when
 * one exists, otherwise the event's phase in door terms.
 *
 * An arrival outranks the phase, so a checked-in ticket still reports as such
 * after its event ends — the record is permanent, the button is not
 * (issue #46: check-in is one-time and irreversible).
 *
 * The event boundaries come from `eventPhase`, which mirrors the backend's
 * check-in window, so the page cannot disagree with the API about whether
 * an event has started or ended.
 */
export function checkInState(
  ticket: Pick<TicketRead, 'checked_in_at'> & { event: Pick<TicketRead['event'], 'starts_at' | 'ends_at'> },
  now: Date = new Date(),
): CheckInState {
  if (ticket.checked_in_at != null) {
    return { state: 'checked-in', checkedInAt: ticket.checked_in_at };
  }
  return { state: eventPhase(ticket.event, now) };
}
