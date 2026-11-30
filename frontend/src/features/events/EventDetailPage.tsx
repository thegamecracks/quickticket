import { useState } from 'react';
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router';
import { useGetEvent } from '../../api';
import GoogleMap from '../../components/GoogleMap';
import Markdown from '../../components/Markdown';
import PageLayout from '../../components/PageLayout';
import { SkeletonText } from '../../components/Skeleton';
import SkeletonImage from '../../components/SkeletonImage';
import { calcTimeMediumRange, formatDateLong } from '../../lib/general';
import { bannerUrl, EVENT_PLACEHOLDER, thumbnailUrl } from '../../lib/images';
import { getMockTicketCount } from '../../lib/mocks';

export default function EventDetailPage() {
  const { id } = useParams<{ id: string }>();
  // The route is /events/:id, so this only redirects on a malformed URL.
  if (!id) {
    return <Navigate to="/events" replace />;
  }
  return <EventDetailView id={id} />;
}

function EventDetailView({ id }: { id: string }) {
  const { data: event, isPending, isError, refetch } = useGetEvent({ eventId: id });
  const navigate = useNavigate();
  const location = useLocation();
  const [noticeVisible, setNoticeVisible] = useState(true);
  // Set by EventForm when the event saved but an image upload failed.
  const uploadFailed = (location.state as { uploadFailed?: string[] } | null)?.uploadFailed;

  const handleCheckoutClick = () => {
    navigate(`/events/${id}/checkout`);
  };

  if (isPending) {
    return (
      <PageLayout fallbackTitle="Events" back={{ to: '/events' }}>
        <SkeletonText lines={6} />
      </PageLayout>
    );
  }

  if (isError || !event) {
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
    <PageLayout title={event?.display_name} fallbackTitle="Event" back={{ to: '/events' }}>
      {uploadFailed?.length
        ? noticeVisible && (
            <div role="status" className="mt-2 alert alert-info alert-vertical sm:alert-horizontal">
              <span>
                The event was saved, but the {uploadFailed.join(' and ')} failed to upload. Re-upload
                {uploadFailed.length > 1 ? ' them' : ' it'} from{' '}
                <Link to="/myEvents" className="link">
                  My Events
                </Link>
                .
              </span>
              <button type="button" className="btn btn-sm" onClick={() => setNoticeVisible(false)}>
                Dismiss
              </button>
            </div>
          )
        : null}
      {event && (
        <div className="mt-2">
          <figure>
            <SkeletonImage
              key={event.id}
              sources={[bannerUrl('events', event.id), thumbnailUrl('events', event.id), EVENT_PLACEHOLDER]}
              alt={event.display_name}
              className="h-48 w-full object-cover"
            />
          </figure>

          <div className="flex lg:flex-row flex-col mt-4">
            <div className="flex-1 space-y-4">
              <h3 className="font-semibold text-xl">Description</h3>
              <Markdown content={event.description} />
            </div>
            <div className="flex-1 space-y-4">
              <h3 className="font-semibold text-xl">
                <span className="text-2xl font-semibold block">
                  Location{' '}
                  <Link className="link link-primary" to={`/venue/${event.venue.id}`}>
                    {event.venue.location_name}
                  </Link>
                </span>
              </h3>
              {event.venue.location_coords ? (
                <GoogleMap latitude={event.venue.location_coords?.lat} longitude={event.venue.location_coords?.lng} />
              ) : (
                <p>not valid location</p>
              )}
            </div>
          </div>
          {/* Event information */}
          <p>{formatDateLong(event.starts_at)}</p>
          <p>{calcTimeMediumRange(event.starts_at, event.ends_at)}</p>

          {/* Price and availability */}
          <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
            {/* TODO: replace with actual ticket count to check against max attendees */}
            {event.max_attendees >= getMockTicketCount(event.id) !== false ? (
              <span className="badge badge-primary">
                ${event.ticket_price.amount} {event.ticket_price.currency}
              </span>
            ) : (
              <span className="badge badge-error">Sold Out</span>
            )}
            <button type="button" className="btn btn-primary" onClick={() => handleCheckoutClick()}>
              Checkout
            </button>
          </div>
        </div>
      )}
    </PageLayout>
  );
}
