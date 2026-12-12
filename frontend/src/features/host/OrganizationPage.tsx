import { Link, Navigate, useNavigate } from 'react-router';
import { useGetOrganization } from '../../api';
import PageLayout from '../../components/PageLayout';
import { SkeletonListRow } from '../../components/Skeleton';
import SkeletonImage from '../../components/SkeletonImage';
import { useAuth } from '../../lib/auth';
import { organizationEditPath, venuePath } from '../../lib/entityPaths';
import { EVENT_PLACEHOLDER, thumbnailUrl } from '../../lib/images';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';

export default function OrganizationPage() {
  const id = useEntityId();

  if (!id) {
    return <Navigate to="/events" replace />;
  }

  return <OrganizationView organizationId={id} />;
}

function OrganizationView({ organizationId }: { organizationId: string }) {
  const navigate = useNavigate();
  const { data: org, isPending, isError, refetch } = useGetOrganization({ organizationId });
  usePageTitle(org?.display_name ?? 'Organization');
  const { isOrganizationAdministrator } = useAuth();
  const canEdit = org ? isOrganizationAdministrator(org.id) : false;

  if (isPending) {
    return (
      <PageLayout fallbackTitle="Organization" back>
        <OrganizationSkeleton />
      </PageLayout>
    );
  }

  if (isError || !org) {
    return (
      <PageLayout fallbackTitle="Organization" back>
        <div className="rounded-xl border border-base-300 bg-base-200 p-8 text-center">
          <p className="text-base-content/70">Unable to load this organization.</p>
          <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
            Try again
          </button>
        </div>
      </PageLayout>
    );
  }

  return (
    <PageLayout
      title={org.display_name}
      back
      actions={
        canEdit ? (
          <Link to={organizationEditPath(org)} className="btn btn-primary">
            Edit Organization
          </Link>
        ) : undefined
      }
    >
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
            <button
              type="button"
              className="btn btn-outline btn-primary max-sm:col-start-2! max-sm:row-start-2! self-start sm:self-center sm:justify-self-end"
              onClick={() => navigate(venuePath(venue))}
            >
              View
            </button>
          </li>
        ))}
      </ul>
    </PageLayout>
  );
}

/** Mirrors the organization's venue list — rows with a single View action. */
function OrganizationSkeleton() {
  return (
    <div aria-live="polite">
      <span className="sr-only">Loading organization...</span>
      <ul className="list">
        <SkeletonListRow actions="view" />
        <SkeletonListRow actions="view" />
        <SkeletonListRow actions="view" />
        <SkeletonListRow actions="view" />
      </ul>
    </div>
  );
}
