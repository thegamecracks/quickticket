import type { EventRead } from '../api/model';

export type EventPhase = 'upcoming' | 'ongoing' | 'ended';

// get enum value for current time to decide if editing event is still permissible
export function eventPhase(event: Pick<EventRead, 'starts_at' | 'ends_at'>, now: Date = new Date()): EventPhase {
  const time = now.getTime();
  if (time < new Date(event.starts_at).getTime()) return 'upcoming';
  if (time < new Date(event.ends_at).getTime()) return 'ongoing';
  return 'ended';
}
