import { useProfileAddresses, useProfileOrganizationMembers } from '../../api';
import PageLayout from '../../components/PageLayout';
import { useAuth } from '../../lib/auth';
import { isAdministrator } from '../../lib/organizations';

export default function AccountSettingsPage() {
  const { user } = useAuth();
  const { data: addresses } = useProfileAddresses({ query: { enabled: user != null } });
  const { data: members } = useProfileOrganizationMembers({ query: { enabled: user != null } });

  return (
    <PageLayout title="Account Settings">
      <div className="flex flex-col text-accent space-y-5">
        <p>Id: {user?.id}</p>
        <p>Joined: {user?.created_at}</p>
        <p>Display Name: {user?.display_name}</p>
        <p>Email: {user?.email}</p>
        <p>
          Full Name: {user?.first_name} {user?.last_name}
        </p>
        <p>
          Addresses:{' '}
          {addresses?.length
            ? addresses.map((a) => `${a.line_1}, ${a.city}, ${a.province} ${a.postal_code}`).join(' | ')
            : 'none'}
        </p>
        <p>
          Organizations:{' '}
          {members?.length
            ? members.map((m) => (isAdministrator(m) ? `${m.organization_id} (admin)` : m.organization_id)).join(', ')
            : 'none'}
        </p>
      </div>
    </PageLayout>
  );
}
