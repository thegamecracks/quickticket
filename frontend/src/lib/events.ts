import type { EventRead } from '../api/model';

export type EventPhase = 'upcoming' | 'ongoing' | 'ended';

/**
 * The phase an event is in at `now`, and the single definition of both
 * boundaries: an event is ongoing from its start instant and ended from its
 * end instant, mirroring the backend's edit lock
 * (`backend/src/quickticket/routers/events.py`).
 *
 * Anything asking "is this event past/over?" should go through this (directly
 * or via `isEventPast`) rather than comparing dates on its own.
 */
export function eventPhase(event: Pick<EventRead, 'starts_at' | 'ends_at'>, now: Date = new Date()): EventPhase {
  const time = now.getTime();
  if (time < new Date(event.starts_at).getTime()) return 'upcoming';
  if (time < new Date(event.ends_at).getTime()) return 'ongoing';
  return 'ended';
}
