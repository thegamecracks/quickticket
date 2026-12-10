import type { ProfileLocation } from '../api/model';

const storageKey = (userId: string) =>
  `quickticket:active-location:${userId}`;

export function getActiveLocationId(userId: string): string | null {
  try {
    return localStorage.getItem(storageKey(userId));
  } catch {
    return null;
  }
}

export function setActiveLocationId(
  userId: string,
  locationId: string,
): void {
  try {
    localStorage.setItem(storageKey(userId), locationId);
  } catch {
    // Storage may be unavailable.
  }
}

export function getActiveLocation(
  userId: string,
  locations: ProfileLocation[],
): ProfileLocation | undefined {
  const activeId = getActiveLocationId(userId);

  return locations.find((location) => location.id === activeId)
    ?? locations[0];
}