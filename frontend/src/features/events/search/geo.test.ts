import { describe, expect, test } from 'bun:test';
import { geoRefinementFilter } from './geo';

describe('event geo refinement', () => {
  test('builds a radius filter in meters', () => {
    expect(geoRefinementFilter({ label: 'Toronto, ON, Canada', lat: 43.65, lng: -79.38, radiusKm: 25 })).toBe(
      '_geoRadius(43.65, -79.38, 25000)',
    );
  });

  test('rounds fractional radii to whole meters', () => {
    expect(geoRefinementFilter({ label: 'Somewhere', lat: 0, lng: 0, radiusKm: 5.5 })).toBe('_geoRadius(0, 0, 5500)');
  });
});
