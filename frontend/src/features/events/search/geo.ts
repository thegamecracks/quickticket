/** The geo refinement of the event search. */

export type EventGeoRefinement = {
  /** The picked place's name, shown in the filter and the URL. */
  label: string;
  lat: number;
  lng: number;
  /** The search radius around the place, in kilometers. */
  radiusKm: number;
};

export const GEO_RADIUS_KM_OPTIONS: readonly number[] = [5, 10, 25, 50, 100];

export const DEFAULT_GEO_RADIUS_KM = 25;

/**
 * The Meilisearch filter for a geo refinement: a radius around the picked
 * place. `_geoRadius` is the only expression that may use the reserved `_geo`
 * coordinates.
 */
export function geoRefinementFilter(refinement: EventGeoRefinement): string {
  return `_geoRadius(${refinement.lat}, ${refinement.lng}, ${Math.round(refinement.radiusKm * 1000)})`;
}
