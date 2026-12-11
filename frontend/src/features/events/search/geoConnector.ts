import type { AlgoliaSearchHelper as Helper, SearchParameters } from 'algoliasearch-helper';
import { useConnector } from 'react-instantsearch';
import { type EventGeoRefinement, geoRefinementFilter } from './geo';
import type { EventIndexUiState } from './routing';

const GEO_RADIUS_PATTERN = /^_geoRadius\((-?[\d.]+), (-?[\d.]+), (\d+)\)$/;

/** The widget's render state. InstantSearch injects itself into it for `useConnector` to read back. */
type GeoRenderState = {
  geo: EventGeoRefinement | undefined;
  refine: (refinement: EventGeoRefinement | undefined) => void;
  instantSearchInstance?: unknown;
};

/** The search parameters this widget owns. `geoLabel` is never forwarded to Meilisearch. */
type GeoSearchParameters = SearchParameters & { geoLabel?: string };

/** Read the geo refinement back from the search parameters it was applied as. */
function geoFromParameters(state: SearchParameters): EventGeoRefinement | undefined {
  const { filters, geoLabel } = state as GeoSearchParameters;
  const match = typeof filters === 'string' ? filters.match(GEO_RADIUS_PATTERN) : null;
  if (!match || !geoLabel) return undefined;
  return { label: geoLabel, lat: Number(match[1]), lng: Number(match[2]), radiusKm: Number(match[3]) / 1000 };
}

/**
 * Set (or clear) the refinement's search parameters, resetting the page so the
 * narrowed results start over. Parameters set to `undefined` are removed.
 */
function withGeoParameters(state: SearchParameters, refinement: EventGeoRefinement | undefined): SearchParameters {
  const parameters = {
    filters: refinement ? geoRefinementFilter(refinement) : undefined,
    geoLabel: refinement?.label,
  } as Parameters<SearchParameters['setQueryParameters']>[0];
  return state.setQueryParameters(parameters).resetPage();
}

/**
 * The connector behind the venue location filter.
 *
 * InstantSearch keeps widget state only for keys it can derive back from the
 * search parameters, so the refinement is applied as the `filters` search
 * parameter — the one the instant-meilisearch adapter forwards to Meilisearch
 * unchanged — and the picked place's label rides along as a `geoLabel`
 * parameter the adapter never forwards. The `geo` uiState key this owns is
 * what `routing.ts` shares through the URL.
 */
function connectGeoRefinement(renderFn: (renderState: GeoRenderState, isFirstRender: boolean) => void) {
  return () => {
    const getRenderState = ({ helper }: { helper: Helper }) => ({
      geo: geoFromParameters(helper.state),
      refine: (refinement: EventGeoRefinement | undefined) => {
        helper.setState(withGeoParameters(helper.state, refinement)).search();
      },
    });

    return {
      $$type: 'qt.geoRefinement',
      init: (options: Parameters<typeof getRenderState>[0] & { instantSearchInstance: unknown }) =>
        renderFn({ ...getRenderState(options), instantSearchInstance: options.instantSearchInstance }, true),
      render: (options: Parameters<typeof getRenderState>[0] & { instantSearchInstance: unknown }) =>
        renderFn({ ...getRenderState(options), instantSearchInstance: options.instantSearchInstance }, false),
      dispose: ({ state }: { state: SearchParameters }) => withGeoParameters(state, undefined),
      getWidgetRenderState: (options: Parameters<typeof getRenderState>[0]) => getRenderState(options),
      getWidgetUiState: (uiState: EventIndexUiState, { searchParameters }: { searchParameters: SearchParameters }) => {
        const geo = geoFromParameters(searchParameters);
        if (geo) return { ...uiState, geo };
        if (uiState.geo === undefined) return uiState;
        const { geo: _dropped, ...rest } = uiState;
        return rest;
      },
      getWidgetSearchParameters: (searchParameters: SearchParameters, { uiState }: { uiState: EventIndexUiState }) =>
        withGeoParameters(searchParameters, uiState.geo),
    };
  };
}

/** The venue location refinement: the current geo refinement, and `refine` to change it. */
export function useGeoRefinement(): {
  geo: EventGeoRefinement | undefined;
  refine: (refinement: EventGeoRefinement | undefined) => void;
} {
  return useConnector(connectGeoRefinement as unknown as Parameters<typeof useConnector>[0], {}) as {
    geo: EventGeoRefinement | undefined;
    refine: (refinement: EventGeoRefinement | undefined) => void;
  };
}
