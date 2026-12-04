import type { Point } from './types';

type GeocodingLibrary = NonNullable<ReturnType<typeof import('@vis.gl/react-google-maps').useMapsLibrary<'geocoding'>>>;

/**
 * Reverse geocodes coordinates into a formatted address, e.g.
 * "2521 Catherine St, Dorchester, ON N0L 1G0, Canada".
 *
 * Goes through the Maps SDK because the site's API key is referrer-restricted,
 * which the Geocoding web service refuses. Returns null when nothing matches or
 * the lookup fails, so callers can fall back to the coordinates.
 */
export async function reverseGeocodeAddress(library: GeocodingLibrary, point: Point): Promise<string | null> {
  try {
    const { results } = await new library.Geocoder().geocode({
      location: { lat: point.lat, lng: point.lng },
    });

    return results[0]?.formatted_address ?? null;
  } catch (error) {
    console.error('Reverse geocoding failed for:', point, error);
    return null;
  }
}
