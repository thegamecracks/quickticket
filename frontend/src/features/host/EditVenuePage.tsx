import { Navigate } from 'react-router';
import { useEntityId } from '../../lib/useEntityId';
import VenueEditorPage from './VenueForm';

export default function EditVenuePage() {
  const id = useEntityId();

  if (!id) {
    return <Navigate to="/events" replace />;
  }

  return <VenueEditorPage venueId={id} />;
}
