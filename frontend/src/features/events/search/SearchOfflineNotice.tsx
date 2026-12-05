/**
 * Shown when Meilisearch was reachable but the search itself failed, so the
 * page fell back to the REST feed. The retry re-reads the config and remounts
 * the search UI, which is what clears the adapter's cached responses.
 */
export default function SearchOfflineNotice({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="mb-8 flex flex-col items-start gap-4 rounded-xl border border-base-300 bg-base-200 p-4 sm:flex-row sm:items-center sm:justify-between">
      <p className="text-base-content/70">Event searching is offline. Sorry for the inconvenience!</p>
      <button type="button" className="btn btn-outline btn-sm" onClick={onRetry}>
        Try again
      </button>
    </div>
  );
}
