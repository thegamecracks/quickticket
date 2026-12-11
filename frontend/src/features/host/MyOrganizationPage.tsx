import { Link, useNavigate } from 'react-router';

import { useGetOrganization, useProfileOrganizationMembers } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonButton, SkeletonListRow } from '../../components/Skeleton';
import SkeletonImage from '../../components/SkeletonImage';
import { useAuth } from '../../lib/auth';
import {
  eventEditPath,
  eventPath,
  organizationAnalyticsPath,
  organizationEditPath,
  venueEditPath,
  venuePath,
} from '../../lib/entityPaths';
import { EVENT_PLACEHOLDER, thumbnailUrl } from '../../lib/images';
import { isAdministrator } from '../../lib/organizations';
import { usePageTitle } from '../../lib/usePageTitle';

/**
 * The signed-in organizer's own organization: its venues (with a link to
 * edit each) and every event held at them.
 */
export default function MyOrganizationPage() {
  const { user } = useAuth();

  // A user owns at most one organization; any administrator membership is it.
  const { data: members, isPending: membersPending } = useProfileOrganizationMembers({
    query: { enabled: user != null },
  });
  const orgId = members?.find(isAdministrator)?.organization_id;

  if (user === undefined || (user != null && membersPending)) {
    return (
      <PageLayout fallbackTitle="My Organization" actions={<SkeletonButton width="w-36" />}>
        <MyOrganizationSkeleton />
      </PageLayout>
    );
  }

  if (!user) {
    return <PageLayout fallbackTitle="My Organization">{null}</PageLayout>;
  }

  if (!orgId) {
    return (
      <PageLayout fallbackTitle="My Organization">
        <div className="rounded-xl border border-base-300 bg-base-200 px-6 py-12 text-center">
          <h2 className="text-xl font-semibold">No Organization Yet</h2>
          <p className="mt-2 text-base-content/70">
            Creating your first event sets up an organization to host it under.
          </p>
          <Link to="/createEvent" className="btn btn-primary mt-5">
            Create an Event
          </Link>
        </div>
      </PageLayout>
    );
  }

  return <MyOrganizationView organizationId={orgId} />;
}

function MyOrganizationView({ organizationId }: { organizationId: string }) {
  const navigate = useNavigate();
  const { data: org, isPending, isError, refetch } = useGetOrganization({ organizationId });
  usePageTitle(org?.display_name ?? 'My Organization');

  if (isPending) {
    return (
      <PageLayout fallbackTitle="My Organization" actions={<SkeletonButton width="w-36" />}>
        <MyOrganizationSkeleton />
      </PageLayout>
    );
  }

  if (isError || !org) {
    return (
      <PageLayout fallbackTitle="My Organization">
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">Unable to load your organization.</p>
          <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
            Try again
          </button>
        </div>
      </PageLayout>
    );
  }

  const events = org.venues.flatMap((venue) => venue.events.map((event) => ({ event, venue })));

  return (
    <PageLayout
      title={org.display_name}
      fallbackTitle="My Organization"
      actions={
        <Link to={organizationEditPath(org)} className="btn btn-primary">
          Edit Organization
        </Link>
      }
    >
      <div className="space-y-10">
        <div>
          <Link to={organizationAnalyticsPath(org)} className="btn btn-outline btn-primary">
            View analytics
          </Link>
        </div>

        {/* Venues */}
        <section className="space-y-4">
          <h2 className="text-lg font-semibold">Venues</h2>

          {org.venues.length === 0 ? (
            <p className="text-base-content/70">No venues have been added to this organization yet.</p>
          ) : (
            <ul className="list">
              {org.venues.map((venue) => (
                <li className="list-row max-sm:grid-cols-[auto_1fr]! max-sm:grid-flow-row!" key={venue.id}>
                  <figure className="h-20 w-32 shrink-0 max-sm:row-span-2 max-sm:self-center overflow-hidden rounded-lg bg-base-300">
                    <SkeletonImage
                      sources={[thumbnailUrl('venues', venue.id), EVENT_PLACEHOLDER]}
                      alt={venue.display_name}
                      className="h-full w-full object-cover"
                    />
                  </figure>

                  <div className="max-sm:col-start-2">{venue.display_name}</div>

                  <div className="max-sm:col-start-2! max-sm:row-start-2! flex flex-wrap items-center gap-2 self-start sm:self-center">
                    <button
                      type="button"
                      className="btn btn-outline btn-primary"
                      onClick={() => navigate(venuePath(venue))}
                    >
                      View
                    </button>
                    <Link to={venueEditPath(venue)} className="btn btn-primary">
                      Edit
                    </Link>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="space-y-4">
          <h2 className="text-lg font-semibold">Events</h2>

          {events.length === 0 ? (
            <p className="text-base-content/70">No events have been held at this organization's venues yet.</p>
          ) : (
            <ul className="list">
              {events.map(({ event, venue }) => (
                <li className="list-row max-sm:grid-cols-[auto_1fr]! max-sm:grid-flow-row!" key={event.id}>
                  <figure className="h-20 w-32 shrink-0 max-sm:row-span-2 max-sm:self-center overflow-hidden rounded-lg bg-base-300">
                    <SkeletonImage
                      sources={[thumbnailUrl('events', event.id), EVENT_PLACEHOLDER]}
                      alt={event.display_name}
                      className="h-full w-full object-cover"
                    />
                  </figure>

                  <div className="max-sm:col-start-2">
                    {event.display_name}
                    <p className="text-xs text-base-content/70">{venue.display_name}</p>
                  </div>

                  <div className="max-sm:col-start-2! max-sm:row-start-2! flex flex-wrap items-center gap-2 self-start sm:self-center">
                    <button
                      type="button"
                      className="btn btn-outline btn-primary"
                      onClick={() => navigate(eventPath(event))}
                    >
                      View
                    </button>
                    <Link to={eventEditPath(event)} className="btn btn-primary">
                      Edit
                    </Link>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </PageLayout>
  );
}

/** Mirrors the organization page (analytics button, Venues and Events
 * sections) for both the auth and the organization loading phases. */
function MyOrganizationSkeleton() {
  return (
    <div aria-live="polite">
      <span className="sr-only">Loading your organization...</span>
      <div className="space-y-10" aria-hidden="true">
        <div>
          <SkeletonButton width="w-36" />
        </div>

        <section className="space-y-4">
          <div className="skeleton h-6 w-20" />
          <ul className="list">
            <SkeletonListRow />
            <SkeletonListRow />
          </ul>
        </section>

        <section className="space-y-4">
          <div className="skeleton h-6 w-20" />
          <ul className="list">
            <SkeletonListRow infoLines={1} />
            <SkeletonListRow infoLines={1} />
          </ul>
        </section>
      </div>
    </div>
  );
}
