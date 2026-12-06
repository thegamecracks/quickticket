import { Navigate } from 'react-router';
import { useEntityId } from '../../lib/useEntityId';
import OrganizationEditorPage from './OrganizationForm';

export default function EditOrganizationPage() {
  const id = useEntityId();

  if (!id) {
    return <Navigate to="/myOrganization" replace />;
  }

  return <OrganizationEditorPage organizationId={id} />;
}
