/**
 * The adapter wraps every failure in a plain `Error` whose `cause` is the
 * underlying meilisearch-js error. `MeilisearchApiError` keeps the HTTP
 * `response`, which tells an answer from Meilisearch (unknown index, rejected
 * filter, refused key) apart from a transport failure (Meilisearch offline).
 *
 * @returns The message to show when Meilisearch answered with an error, or
 * `undefined` when the search never reached it — the case worth falling back on.
 */
export function getSearchApiErrorMessage(error: unknown): string | undefined {
  if (!(error instanceof Error)) return undefined;

  const cause = error.cause;
  const isApiError =
    typeof cause === 'object' &&
    cause !== null &&
    ('response' in cause || ('name' in cause && cause.name === 'MeilisearchApiError'));

  return isApiError ? error.message || 'Search failed.' : undefined;
}
