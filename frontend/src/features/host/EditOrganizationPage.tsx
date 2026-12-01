import { Navigate, useParams } from 'react-router';
import OrganizationEditorPage from './OrganizationForm';

export default function EditOrganizationPage() {
  const { id } = useParams<{ id: string }>();

  if (!id) {
    return <Navigate to="/myOrganization" replace />;
  }

  return <OrganizationEditorPage organizationId={id} />;
}
