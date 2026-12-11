import { Link } from 'react-router';

import { useGetOrganization, useProfileOrganizationMembers } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonListRow } from '../../components/Skeleton';
import SkeletonImage from '../../components/SkeletonImage';
import { useAuth } from '../../lib/auth';
import { venueEditPath, venuePath } from '../../lib/entityPaths';
import { EVENT_PLACEHOLDER, thumbnailUrl } from '../../lib/images';
import { isAdministrator } from '../../lib/organizations';
import { usePageTitle } from '../../lib/usePageTitle';

export default function MyVenuesPage() {
  const { user } = useAuth();
  usePageTitle('My Venues');

  const {
    data: members,
    isPending,
    isError,
  } = useProfileOrganizationMembers({
    query: { enabled: user != null },
  });

  const orgId = members?.find(isAdministrator)?.organization_id;

  if (user === undefined || (user != null && isPending)) {
    return (
      <PageLayout fallbackTitle="My Venues">
        <MyVenuesSkeleton />
      </PageLayout>
    );
  }

  if (!user) {
    return <PageLayout fallbackTitle="My Venues">{null}</PageLayout>;
  }

  if (isError) {
    return (
      <PageLayout fallbackTitle="My Venues">
        <p>Unable to load your organization.</p>
      </PageLayout>
    );
  }

  if (!orgId) {
    return (
      <PageLayout fallbackTitle="My Venues">
        <p>No organization found.</p>
      </PageLayout>
    );
  }

  return <MyVenuesView organizationId={orgId} />;
}

function MyVenuesView({ organizationId }: { organizationId: string }) {
  const { data: org, isPending, isError, refetch } = useGetOrganization({ organizationId });

  if (isPending) {
    return (
      <PageLayout fallbackTitle="My Venues">
        <MyVenuesSkeleton />
      </PageLayout>
    );
  }

  if (isError || !org) {
    return (
      <PageLayout fallbackTitle="My Venues">
        <p>Unable to load your venues.</p>
        <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
          Try again
        </button>
      </PageLayout>
    );
  }

  return (
    <PageLayout title="My Venues" fallbackTitle="My Venues">
      {org.venues.length === 0 ? (
        <p className="text-base-content/70">No venues have been added yet.</p>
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
                <Link to={venuePath(venue)} className="btn btn-outline btn-primary">
                  View
                </Link>
                <Link to={venueEditPath(venue)} className="btn btn-primary">
                  Edit
                </Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </PageLayout>
  );
}

/** Mirrors the venues list — a few rows with View/Edit actions. */
function MyVenuesSkeleton() {
  return (
    <div aria-live="polite">
      <span className="sr-only">Loading your venues...</span>
      <ul className="list">
        <SkeletonListRow />
        <SkeletonListRow />
        <SkeletonListRow />
      </ul>
    </div>
  );
}
