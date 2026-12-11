import { useState } from 'react';
import PlaceAutocomplete from '../../../components/PlaceAutocomplete';
import { DEFAULT_GEO_RADIUS_KM, type EventGeoRefinement, GEO_RADIUS_KM_OPTIONS } from './geo';
import { useGeoRefinement } from './geoConnector';

/**
 * The venue location filter: a Places autocomplete that narrows results to
 * events within a radius of the picked place.
 *
 * This replaces a facet search on `venue.location_name`, which only
 * prefix-matches the first word of the stored full addresses, so searching for
 * any city returned nothing. Meilisearch has no facet counts for a radius, so
 * none are shown, and events at venues without coordinates never match one.
 *
 * Requires a `MapsProvider` ancestor that loads the `places` library.
 */
export default function GeoLocationFilter() {
  const [text, setText] = useState('');
  const { geo, refine } = useGeoRefinement();

  const update = (changes: Partial<EventGeoRefinement>) => {
    if (!geo) return;
    refine({ ...geo, ...changes });
  };

  return (
    <fieldset>
      <legend className="mb-3 text-sm font-semibold">Venue location</legend>
      {geo ? (
        <>
          <div className="flex items-center gap-2">
            <span className="badge badge-primary max-w-full truncate">{geo.label}</span>
            <button
              type="button"
              className="btn btn-ghost btn-xs"
              onClick={() => refine(undefined)}
              aria-label="Remove venue location filter"
            >
              x
            </button>
          </div>
          <label className="mt-2 flex items-center gap-2 text-xs text-muted">
            Within
            <select
              className="select select-bordered select-sm"
              value={geo.radiusKm}
              onChange={(event) => update({ radiusKm: Number(event.target.value) })}
            >
              {GEO_RADIUS_KM_OPTIONS.map((km) => (
                <option key={km} value={km}>
                  {km} km
                </option>
              ))}
            </select>
          </label>
        </>
      ) : (
        <PlaceAutocomplete
          id="event-geo-location"
          value={text}
          onTextChange={setText}
          onPick={(place) => {
            const { coords } = place;
            if (!coords) return;
            setText('');
            refine({
              label: place.addressText,
              lat: coords.lat,
              lng: coords.lng,
              radiusKm: DEFAULT_GEO_RADIUS_KM,
            });
          }}
          placeholder="Search cities or postal codes"
          inline
        />
      )}
    </fieldset>
  );
}
