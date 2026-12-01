import { useProfileAddresses, useProfileOrganizationMembers } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonRows } from '../../components/Skeleton';
import { useAuth } from '../../lib/auth';
import { formatDateLong } from '../../lib/general';
import { isAdministrator } from '../../lib/organizations';
import ThemeSelect from './ThemeSelect';

export default function AccountSettingsPage() {
  const { user, login } = useAuth();
  const { data: userAddresses, isPending: addressesPending } = useProfileAddresses({
    query: { enabled: user != null },
  });
  const { data: organizationMembers, isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null },
  });

  if (user === undefined || (user != null && (addressesPending || membersPending))) {
    return (
      <PageLayout fallbackTitle="Account Settings">
        <SkeletonRows rows={3} />
      </PageLayout>
    );
  }

  if (!user) {
    return (
      <PageLayout title="Account Settings">
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-muted">Sign in to see your account details.</p>
          <button
            type="button"
            className="btn btn-primary mt-4"
            onClick={() => login(`${window.location.origin}/settings`)}
          >
            Sign in
          </button>
        </div>
      </PageLayout>
    );
  }

  const addresses = (userAddresses ?? []).map(
    (address) => `${address.line_1}, ${address.city}, ${address.province} ${address.postal_code}`,
  );
  const memberships = organizationMembers ?? [];

  return (
    <PageLayout title="Account Settings">
      <div className="space-y-5">
        <section className="space-y-4 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
          <div className="border-b border-base-300 pb-3">
            <h2 className="text-lg font-semibold">Appearance</h2>
            <p className="mt-1 text-sm text-muted">Choose the theme used across QuickTicket. Saved in this browser.</p>
          </div>

          <div className="grid grid-cols-1 items-center gap-x-6 gap-y-2 sm:grid-cols-[10rem_1fr]">
            <label htmlFor="theme" className="text-sm font-medium">
              Theme
            </label>

            <div className="max-w-xs">
              <ThemeSelect />
            </div>
          </div>

          <div className="grid grid-cols-1 items-center gap-x-6 gap-y-2 sm:grid-cols-[10rem_1fr]">
            <span className="text-sm text-muted">Preview</span>

            {/* Decorative: the theme's own colours on the controls it themes. */}
            <div className="flex flex-wrap items-center gap-2" aria-hidden>
              <span className="btn btn-primary btn-sm pointer-events-none">Primary</span>
              <span className="btn btn-secondary btn-sm pointer-events-none">Secondary</span>
              <span className="btn btn-accent btn-sm pointer-events-none">Accent</span>
            </div>
          </div>
        </section>

        <section className="space-y-4 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
          <div className="border-b border-base-300 pb-3">
            <h2 className="text-lg font-semibold">Account</h2>
            <p className="mt-1 text-sm text-muted">Details from your QuickTicket profile.</p>
          </div>

          <dl className="grid grid-cols-1 items-baseline gap-x-6 gap-y-3 text-sm sm:grid-cols-[10rem_1fr]">
            <dt className="text-muted">Display Name</dt>
            <dd>{user.display_name}</dd>

            <dt className="text-muted">Full Name</dt>
            <dd>
              {user.first_name} {user.last_name}
            </dd>

            <dt className="text-muted">Email</dt>
            <dd className="wrap-break-word">{user.email}</dd>

            <dt className="text-muted">Joined</dt>
            <dd>{formatDateLong(user.created_at)}</dd>

            <dt className="text-muted">Addresses</dt>
            <dd>{addresses.length > 0 ? addresses.join(' · ') : <span className="text-muted">None</span>}</dd>

            <dt className="text-muted">Organizations</dt>
            <dd className="font-mono text-xs break-all">
              {memberships.length > 0 ? (
                memberships
                  .map((member) => `${member.organization_id}${isAdministrator(member) ? ' (admin)' : ''}`)
                  .join(', ')
              ) : (
                <span className="font-sans text-sm text-muted">None</span>
              )}
            </dd>

            <dt className="text-muted">Account ID</dt>
            <dd className="font-mono text-xs break-all text-muted">{user.id}</dd>
          </dl>
        </section>
      </div>
    </PageLayout>
  );
}
