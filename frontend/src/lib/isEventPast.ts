import type { EventRead } from '../api/model';
import { eventPhase } from './events';

/**
 * True once the event has ended, i.e. from its end instant onwards.
 *
 * A view of `eventPhase`, not a second definition: the boundary lives in
 * `events.ts`, so tickets, venue pages, and event cards cannot disagree about
 * whether an event is over.
 */
export const isEventPast = (event: Pick<EventRead, 'starts_at' | 'ends_at'>, now: Date = new Date()) =>
  eventPhase(event, now) === 'ended';
