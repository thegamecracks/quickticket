import { useCallback, useState } from 'react';
import PageLayout from '../../components/PageLayout';
import { useSearchClient } from '../../lib/search';
import { usePageTitle } from '../../lib/usePageTitle';
import EventFeed from './EventFeed';
import { EventGridSkeleton } from './EventGrid';
import EventSearch from './search/EventSearch';
import SearchOfflineNotice from './search/SearchOfflineNotice';

type SearchAttempt = {
  /** Bumped on retry: the search UI is remounted, which is how it re-runs. */
  attempt: number;
  /** Set when a search failed although the config had loaded. */
  failed: boolean;
};

/**
 * Lists events, searching through Meilisearch when it is available and falling
 * back to the plain REST feed when it is not. A failed config request means
 * the search was never offered, so the fallback is silent; a search that fails
 * after the config loaded explains itself and offers a retry.
 */
export default function EventsPage() {
  usePageTitle('Events');
  const { searchClient, isPending, isError, refetch } = useSearchClient();
  const [{ attempt, failed }, setSearchAttempt] = useState<SearchAttempt>({ attempt: 0, failed: false });

  const handleSearchUnavailable = useCallback(() => setSearchAttempt((current) => ({ ...current, failed: true })), []);

  const handleRetry = () => {
    // The adapter caches responses per client, so remounting alone would
    // replay the hits it already has instead of asking Meilisearch again.
    searchClient?.clearCache();
    setSearchAttempt((current) => ({ attempt: current.attempt + 1, failed: false }));
    void refetch();
  };

  if (isPending) {
    return (
      <PageLayout title="Events">
        <EventGridSkeleton />
      </PageLayout>
    );
  }

  if (searchClient && !isError && !failed) {
    return (
      <PageLayout className="max-w-7xl" title="Events">
        <EventSearch key={attempt} searchClient={searchClient} onUnavailable={handleSearchUnavailable} />
      </PageLayout>
    );
  }

  // The notice is due once the user has seen search working, or has retried
  // and the config came back down.
  const showNotice = failed || (attempt > 0 && isError);

  return (
    <PageLayout title="Events">
      {showNotice && <SearchOfflineNotice onRetry={handleRetry} />}
      <EventFeed />
    </PageLayout>
  );
}
