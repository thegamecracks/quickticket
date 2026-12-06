import { Link, Navigate } from 'react-router';
import { useGetVenue } from '../../api';
import type { VenueReadEvent } from '../../api/model';
import EventListItem from '../../components/EventListItem';
import GoogleMap from '../../components/GoogleMap';
import Markdown from '../../components/Markdown';
import PageLayout from '../../components/PageLayout';
import { SkeletonText } from '../../components/Skeleton';
import SkeletonImage from '../../components/SkeletonImage';
import { useAuth } from '../../lib/auth';
import { organizationPath, venueEditPath } from '../../lib/entityPaths';
import { bannerUrl, thumbnailUrl, VENUE_PLACEHOLDER } from '../../lib/images';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';

export default function VenuePage() {
  const id = useEntityId();
  // The route is /venue/:id, so this only redirects on a malformed URL.
  if (!id) {
    return <Navigate to="/events" replace />;
  }
  return <VenuePageView id={id} />;
}

function VenuePageView({ id }: { id: string }) {
  const { data: venue, isPending, isError, refetch } = useGetVenue({ venueId: id });
  usePageTitle(venue?.display_name ?? 'Venue');
  const { isOrganizationAdministrator } = useAuth();
  const canEdit = venue ? isOrganizationAdministrator(venue.organization.id) : false;

  if (isPending) {
    return (
      <PageLayout fallbackTitle="Venue" back={{ to: '/events' }}>
        <SkeletonText lines={6} />
      </PageLayout>
    );
  }

  if (isError || !venue) {
    return (
      <PageLayout fallbackTitle="Venue" back={{ to: '/events' }}>
        <p className="text-base-content/70">Failed to load this venue.</p>
        <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
          Try again
        </button>
      </PageLayout>
    );
  }

  return (
    <PageLayout
      title={venue.display_name}
      fallbackTitle="Venue"
      back={{ to: '/events' }}
      actions={
        canEdit ? (
          <Link to={venueEditPath(venue)} className="btn btn-primary">
            Edit Venue
          </Link>
        ) : undefined
      }
    >
      <div>
        <figure className="mb-4">
          <SkeletonImage
            key={venue.id}
            sources={[bannerUrl('venues', venue.id), thumbnailUrl('venues', venue.id), VENUE_PLACEHOLDER]}
            alt={venue.display_name}
            className="h-48 w-full rounded-xl object-cover"
          />
        </figure>
        <span className="text-2xl font-semibold block">
          Venue owned by{' '}
          <Link className="link link-primary" to={organizationPath(venue.organization)}>
            {venue.organization.display_name}
          </Link>
        </span>
        <div className="mt-2">
          <div className="flex lg:flex-row flex-col gap-8">
            <div className="flex-1">
              <h3 className="font-semibold text-xl text-secondary">Description</h3>
              <Markdown content={venue.description} />
            </div>
            <div className="flex-1">
              <h3 className="font-semibold text-xl">
                <span className="text-secondary">Location:</span> {venue.location_name}
              </h3>
              {venue.location_coords ? (
                <GoogleMap latitude={venue.location_coords.lat} longitude={venue.location_coords.lng} />
              ) : (
                <p>not valid location</p>
              )}
            </div>
          </div>

          <h3 className="mt-8 font-semibold text-xl text-secondary">Upcoming Events</h3>
          {venue.events.length > 0 ? (
            <div>
              <p className="text-base-content/70">{venue.events.length} event(s) at this venue.</p>

              <ul className="list">
                {venue.events.map((event: VenueReadEvent) => (
                  <EventListItem key={event.id} event={event} />
                ))}
              </ul>
            </div>
          ) : (
            <p className="text-base-content/70">No upcoming events.</p>
          )}
        </div>
      </div>
    </PageLayout>
  );
}
