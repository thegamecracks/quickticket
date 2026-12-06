import { useParams } from 'react-router';
import { toFullId } from './shortId';

/**
 * The `:id` route param as the full UUID the API expects.
 *
 * Returns `undefined` when the URL carries no ID or one that cannot be
 * decoded, so pages can treat both as the malformed URL they already
 * redirect on.
 */
export function useEntityId(): string | undefined {
  const { id } = useParams<{ id: string }>();
  return id === undefined ? undefined : toFullId(id);
}
