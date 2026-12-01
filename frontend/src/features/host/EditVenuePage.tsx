import { Navigate, useParams } from 'react-router';
import VenueEditorPage from './VenueForm';

export default function EditVenuePage() {
  const { id } = useParams<{ id: string }>();

  if (!id) {
    return <Navigate to="/events" replace />;
  }

  return <VenueEditorPage venueId={id} />;
}
