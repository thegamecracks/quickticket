import { type InstantMeiliSearchInstance, instantMeiliSearch } from '@meilisearch/instant-meilisearch';
import { useMemo } from 'react';
import { useGetSearchConfig } from '../api';

/**
 * One client per Meilisearch config, kept for the app's lifetime: the adapter
 * caches responses per client, and rebuilding it on every render or remount
 * would reset search state and refetch pages it already has.
 */
const searchClients = new Map<string, InstantMeiliSearchInstance>();

function getSearchClient(url: string, apiKey: string): InstantMeiliSearchInstance {
  const configKey = `${url}\n${apiKey}`;

  let searchClient = searchClients.get(configKey);
  if (!searchClient) {
    searchClient = instantMeiliSearch(url, apiKey, { primaryKey: 'id' }).searchClient;
    searchClients.set(configKey, searchClient);
  }

  return searchClient;
}

export type SearchClientState = {
  /** `undefined` until the config has loaded. */
  searchClient: InstantMeiliSearchInstance | undefined;
  isPending: boolean;
  isError: boolean;
  error: unknown;
  /** Re-reads the config, e.g. to check whether Meilisearch came back. */
  refetch: () => void;
};

/**
 * Builds the InstantSearch client from the backend's public Meilisearch URL
 * and search-only key. Callers render a skeleton while `isPending` and a
 * failure message while `isError`.
 */
export function useSearchClient(): SearchClientState {
  const { data, isPending, isError, error, refetch } = useGetSearchConfig();

  const searchClient = useMemo(() => (data ? getSearchClient(data.url, data.api_key) : undefined), [data]);

  return { searchClient, isPending, isError, error, refetch };
}
