/**
 * The active location is kept in localStorage per browser, not on the
 * backend.
 *
 * TODO(#184): let the backend supply the active location (e.g. as part of
 * the profile) so the choice follows the user across devices; until then
 * it only persists on the device that picked it.
 */
import type { ProfileLocation } from '../api/model';

const storageKey = (userId: string) => `quickticket:active-location:${userId}`;

export function getActiveLocationId(userId: string): string | null {
  try {
    return localStorage.getItem(storageKey(userId));
  } catch {
    return null;
  }
}

export function setActiveLocationId(userId: string, locationId: string): void {
  try {
    localStorage.setItem(storageKey(userId), locationId);
  } catch {
    // Storage may be unavailable.
  }
}

export function getActiveLocation(userId: string, locations: ProfileLocation[]): ProfileLocation | undefined {
  const activeId = getActiveLocationId(userId);

  return locations.find((location) => location.id === activeId) ?? locations[0];
}
