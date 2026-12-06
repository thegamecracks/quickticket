import { Navigate } from 'react-router';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';
import VenueEditorPage from './VenueForm';

export default function EditVenuePage() {
  usePageTitle('Edit Venue');
  const id = useEntityId();

  if (!id) {
    return <Navigate to="/events" replace />;
  }

  return <VenueEditorPage venueId={id} />;
}
