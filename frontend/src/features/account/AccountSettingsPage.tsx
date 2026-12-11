import { useQueries } from '@tanstack/react-query';
import { Link } from 'react-router';

import { getGetOrganizationQueryOptions, useProfileOrganizationMembers } from '../../api';
import type { OrganizationRead, ProfileOrganizationMember } from '../../api/model';
import PageLayout from '../../components/PageLayout';
import { useAuth } from '../../lib/auth';
import { organizationEditPath, organizationPath } from '../../lib/entityPaths';
import { formatDateLong } from '../../lib/general';
import { isAdministrator } from '../../lib/organizations';
import { usePageTitle } from '../../lib/usePageTitle';
import SavedLocationsCard, { SavedLocationsCardSkeleton } from './SavedLocationsCard';
import ThemeSelect from './ThemeSelect';

function organizationMemberPath(
  organization: OrganizationRead | null | undefined,
  member: ProfileOrganizationMember,
  isOrganizer: boolean,
) {
  const id = organization ? organization.id : member.organization_id;
  if (isOrganizer) return organizationEditPath({ id });
  return organizationPath(organization ?? { id });
}

export default function AccountSettingsPage() {
  usePageTitle('Account Settings');
  const { user, login } = useAuth();
  const { data: organizationMembers, isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null },
  });

  const memberships = organizationMembers ?? [];
  const organizationQueries = useQueries({
    queries: memberships.map((member) => getGetOrganizationQueryOptions({ organizationId: member.organization_id })),
  });

  if (user === undefined || (user != null && membersPending)) {
    return (
      <PageLayout fallbackTitle="Account Settings">
        <AccountSettingsSkeleton />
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

            <dt className="text-muted">Organizations</dt>
            <dd>
              {memberships.length > 0 ? (
                <span className="flex flex-wrap gap-x-4 gap-y-1">
                  {memberships.map((member, index) => {
                    const query = organizationQueries[index];
                    const organization = query?.data;
                    // Organizers reach the edit page; other members the public
                    // page, which would otherwise show them an error.
                    const isOrganizer = isAdministrator(member);
                    const to = organizationMemberPath(organization, member, isOrganizer);
                    const name = organization?.display_name ?? (query?.isError ? 'Unknown organization' : '…');

                    return (
                      <span key={member.organization_id} className="inline-flex items-baseline gap-1">
                        <Link to={to} className="link link-hover">
                          {name}
                        </Link>
                        {isOrganizer && <span className="text-xs text-muted">(organizer)</span>}
                      </span>
                    );
                  })}
                </span>
              ) : (
                <span className="text-muted">None</span>
              )}
            </dd>

            <dt className="text-muted">Account ID</dt>
            <dd className="font-mono text-xs break-all text-muted">{user.id}</dd>
          </dl>
        </section>

        <SavedLocationsCard />
      </div>
    </PageLayout>
  );
}

/** Mirrors the settings page (Appearance, Account, Saved Locations cards)
 * while the profile resolves. */
function AccountSettingsSkeleton() {
  return (
    <div className="space-y-5" aria-live="polite">
      <span className="sr-only">Loading your settings...</span>
      <div className="space-y-5" aria-hidden="true">
        <section className="space-y-4 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
          <div className="border-b border-base-300 pb-3">
            <div className="skeleton h-6 w-28" />
            <div className="skeleton mt-1 h-4 w-72" />
          </div>

          <div className="grid grid-cols-1 items-center gap-x-6 gap-y-2 sm:grid-cols-[10rem_1fr]">
            <div className="skeleton h-5 w-14" />
            <div className="max-w-xs">
              <div className="skeleton h-11 w-full rounded-lg" />
            </div>
          </div>

          <div className="grid grid-cols-1 items-center gap-x-6 gap-y-2 sm:grid-cols-[10rem_1fr]">
            <div className="skeleton h-4 w-14" />
            <div className="flex flex-wrap items-center gap-2">
              <div className="skeleton h-8 w-24 rounded-field" />
              <div className="skeleton h-8 w-28 rounded-field" />
              <div className="skeleton h-8 w-24 rounded-field" />
            </div>
          </div>
        </section>

        <section className="space-y-4 rounded-xl border border-base-300 bg-base-100 p-5 shadow-sm sm:p-6">
          <div className="border-b border-base-300 pb-3">
            <div className="skeleton h-6 w-20" />
            <div className="skeleton mt-1 h-4 w-64" />
          </div>

          <div className="grid grid-cols-1 items-baseline gap-x-6 gap-y-3 sm:grid-cols-[10rem_1fr]">
            {[0, 1, 2, 3, 4].map((row) => (
              <div key={row} className="contents">
                <div className="skeleton h-4 w-20" />
                <div className="skeleton h-4 w-40" />
              </div>
            ))}
          </div>
        </section>

        <SavedLocationsCardSkeleton />
      </div>
    </div>
  );
}
