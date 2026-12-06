import { Navigate } from 'react-router';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';
import OrganizationEditorPage from './OrganizationForm';

export default function EditOrganizationPage() {
  usePageTitle('Edit Organization');
  const id = useEntityId();

  if (!id) {
    return <Navigate to="/myOrganization" replace />;
  }

  return <OrganizationEditorPage organizationId={id} />;
}
