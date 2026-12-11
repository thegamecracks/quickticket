import { Link, Navigate } from 'react-router';
import { useGetVenue } from '../../api';
import type { VenueReadEvent } from '../../api/model';
import EventListItem from '../../components/EventListItem';
import GoogleMap from '../../components/GoogleMap';
import Markdown from '../../components/Markdown';
import PageLayout from '../../components/PageLayout';
import SkeletonImage from '../../components/SkeletonImage';
import ViewDirectionsButton from '../../components/ViewDirectionsButton';
import { useAuth } from '../../lib/auth';
import { organizationPath, venueEditPath } from '../../lib/entityPaths';
import { bannerUrl, thumbnailUrl, VENUE_PLACEHOLDER } from '../../lib/images';
import { isEventPast } from '../../lib/isEventPast';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';

const byStartsAtAsc = (a: VenueReadEvent, b: VenueReadEvent) =>
  new Date(a.starts_at).getTime() - new Date(b.starts_at).getTime();

const byEndsAtDesc = (a: VenueReadEvent, b: VenueReadEvent) =>
  new Date(b.ends_at).getTime() - new Date(a.ends_at).getTime();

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

  // The API returns venue events unordered. Upcoming reads soonest-first, past
  // reads most-recently-ended-first; both key off one definition of "past".
  const upcoming = venue?.events.filter((event) => !isEventPast(event)).sort(byStartsAtAsc) ?? [];
  const past = venue?.events.filter((event) => isEventPast(event)).sort(byEndsAtDesc) ?? [];

  if (isPending) {
    return (
      <PageLayout fallbackTitle="Venue" back={{ to: '/events' }}>
        <VenuePageSkeleton />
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
                <span className="text-secondary">Location:</span>{' '}
                {venue.location_coords || venue.location_name ? venue.location_name : 'Virtual venue'}
              </h3>
              {venue.location_coords && (
                <>
                  <GoogleMap latitude={venue.location_coords.lat} longitude={venue.location_coords.lng} />
                  <ViewDirectionsButton latitude={venue.location_coords.lat} longitude={venue.location_coords.lng} />
                </>
              )}
            </div>
          </div>

          {venue.events.length === 0 ? (
            <p className="mt-8 text-base-content/70">No events at this venue.</p>
          ) : (
            <div>
              {upcoming.length > 0 && (
                <div className="mt-8">
                  <h3 className="font-semibold text-xl text-secondary">Upcoming Events ({upcoming.length})</h3>
                  <ul className="list">
                    {upcoming.map((event: VenueReadEvent) => (
                      <EventListItem key={event.id} event={event} />
                    ))}
                  </ul>
                </div>
              )}
              {past.length > 0 && (
                <div className="mt-8">
                  <h3 className="font-semibold text-xl text-secondary">Past Events ({past.length})</h3>
                  <ul className="list">
                    {past.map((event: VenueReadEvent) => (
                      <EventListItem key={event.id} event={event} />
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </PageLayout>
  );
}

/** Mirrors the venue page (banner, two columns, event lists) so the layout
 * holds while the venue loads. */
function VenuePageSkeleton() {
  return (
    <div aria-live="polite">
      <span className="sr-only">Loading venue...</span>
      <div aria-hidden="true">
        <figure className="mb-4">
          <div className="skeleton h-48 w-full rounded-xl" />
        </figure>
        <div className="skeleton h-8 w-72 max-sm:w-full" />
        <div className="skeleton mt-1 h-8 w-48 sm:hidden" />
        <div className="mt-2">
          <div className="flex lg:flex-row flex-col gap-8">
            <div className="flex-1">
              <div className="skeleton h-7 w-28" />
              <div className="mt-3 space-y-3">
                <div className="skeleton h-4 w-full" />
                <div className="skeleton h-4 w-11/12" />
                <div className="skeleton h-4 w-3/4" />
              </div>
            </div>
            <div className="flex-1">
              <div className="skeleton h-7 w-48" />
              <div className="skeleton h-80 w-full" />
              <div className="mt-3 space-y-2">
                <div className="skeleton h-4 w-44" />
                <div className="flex flex-wrap gap-2">
                  <div className="skeleton h-10 w-36 rounded-field" />
                  <div className="skeleton h-10 w-40 rounded-field" />
                </div>
              </div>
            </div>
          </div>

          <div className="mt-8">
            <div className="skeleton h-7 w-56" />
            <ul className="list">
              <VenueEventRowSkeleton />
              <VenueEventRowSkeleton />
            </ul>
          </div>
          <div className="mt-8">
            <div className="skeleton h-7 w-48" />
            <ul className="list">
              <VenueEventRowSkeleton />
            </ul>
          </div>
        </div>
      </div>
    </div>
  );
}

/** One EventListItem-shaped row: poster, three text lines, and a View button. */
function VenueEventRowSkeleton() {
  return (
    <li className="list-row items-center gap-4" aria-hidden="true">
      <figure className="h-20 w-32 shrink-0 overflow-hidden rounded-lg bg-base-300">
        <div className="skeleton h-full w-full rounded-none" />
      </figure>
      <div className="space-y-2">
        <div className="skeleton h-5 w-48" />
        <div className="skeleton h-4 w-40" />
        <div className="skeleton h-4 w-28" />
      </div>
      <div>
        <div className="skeleton h-10 w-20 rounded-field" />
      </div>
    </li>
  );
}
