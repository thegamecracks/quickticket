import { useState } from 'react';
import { Link, Navigate, useLocation } from 'react-router';
import { useCreateCheckout, useGetEvent, useGetEventTicketsSold } from '../../api';
import GoogleMap from '../../components/GoogleMap';
import Markdown from '../../components/Markdown';
import PageLayout from '../../components/PageLayout';
import SkeletonImage from '../../components/SkeletonImage';
import ViewDirectionsButton from '../../components/ViewDirectionsButton';
import { apiErrorStatus, formatApiError } from '../../lib/apiErrors';
import { useAuth } from '../../lib/auth';
import { eventEditPath, eventPath, organizationPath, venuePath } from '../../lib/entityPaths';
import { eventPhase } from '../../lib/events';
import { formatDateLongAndTimeShort, formatMoney } from '../../lib/general';
import { bannerUrl, EVENT_PLACEHOLDER, thumbnailUrl } from '../../lib/images';
import { useEntityId } from '../../lib/useEntityId';
import { usePageTitle } from '../../lib/usePageTitle';

// Mirrors MAX_TICKETS_PER_ORDER in backend/src/quickticket/routers/payments.py;
// the backend enforces the authoritative limit.
const MAX_TICKETS_PER_ORDER = 99;

export default function EventDetailPage() {
  const id = useEntityId();
  // The route is /events/:id, so this only redirects on a malformed URL.
  if (!id) {
    return <Navigate to="/events" replace />;
  }
  return <EventDetailView id={id} />;
}

function EventDetailView({ id }: { id: string }) {
  const { data: event, isPending, isError, refetch } = useGetEvent({ eventId: id });
  usePageTitle(event?.display_name ?? 'Event');
  const { data: sold } = useGetEventTicketsSold({ eventId: id });
  const { user, login, isOrganizationAdministrator } = useAuth();
  const location = useLocation();
  const [noticeVisible, setNoticeVisible] = useState(true);
  const [quantity, setQuantity] = useState(1);
  const [purchaseError, setPurchaseError] = useState<string | null>(null);
  const checkout = useCreateCheckout();
  // Set by EventForm when the event saved but an image upload failed.
  const uploadFailed = (location.state as { uploadFailed?: string[] } | null)?.uploadFailed;
  // Set by Stripe's cancel redirect when the buyer backs out of checkout.
  const checkoutCanceled = new URLSearchParams(location.search).get('checkout') === 'canceled';
  const canEdit = event
    ? eventPhase(event) !== 'ended' && isOrganizationAdministrator(event.venue.organization.id)
    : false;

  const isFree = event !== undefined && event.ticket_price.amount <= 0;
  // The backend enforces availability (pending orders reserve capacity) and
  // this count only reflects issued tickets, so treat it as approximate.
  const remaining = event !== undefined && sold !== undefined ? event.max_attendees - sold.tickets_sold : undefined;
  const maxQuantity = Math.min(MAX_TICKETS_PER_ORDER, remaining ?? MAX_TICKETS_PER_ORDER);

  const handlePurchase = async () => {
    if (event === undefined) return;
    setPurchaseError(null);
    try {
      // The backend creates the order and Stripe session; fulfillment
      // (issuing tickets) happens via its webhook once payment succeeds.
      const created = await checkout.mutateAsync({
        pathParams: { eventId: event.id },
        data: { quantity: Math.min(quantity, maxQuantity) },
        params: { redirect_uri: `${window.location.origin}/` },
      });
      // Send the buyer to Stripe's hosted checkout page.
      window.location.assign(created.url);
    } catch (err) {
      if (apiErrorStatus(err) === 401) {
        setPurchaseError('Please sign in to purchase tickets.');
      } else {
        setPurchaseError(formatApiError(err, 'Could not start checkout. Please try again.'));
      }
    }
  };

  if (isPending) {
    return (
      <PageLayout fallbackTitle="Events" back={{ to: '/events' }}>
        <EventDetailSkeleton />
      </PageLayout>
    );
  }

  if (isError || !event) {
    return (
      <PageLayout fallbackTitle="Event" back={{ to: '/events' }}>
        <p className="text-base-content/70">Failed to load this event.</p>
        <button type="button" className="btn btn-primary mt-4" onClick={() => void refetch()}>
          Try again
        </button>
      </PageLayout>
    );
  }

  return (
    <PageLayout
      title={event.display_name}
      fallbackTitle="Event"
      back={{ to: '/events' }}
      actions={
        canEdit ? (
          <Link to={eventEditPath(event)} className="btn btn-primary">
            Edit Event
          </Link>
        ) : undefined
      }
    >
      {checkoutCanceled && noticeVisible && (
        <div role="status" className="mt-2 alert alert-info">
          <span>Checkout was canceled. Your tickets were not purchased.</span>
          <button type="button" className="btn btn-sm" onClick={() => setNoticeVisible(false)}>
            Dismiss
          </button>
        </div>
      )}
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
              <p className="text-base-content/70">
                Organized by{' '}
                <Link className="link link-primary" to={organizationPath(event.venue.organization)}>
                  {event.venue.organization.display_name}
                </Link>
              </p>
              <h3 className="font-semibold text-xl">
                <span className="text-2xl font-semibold block">
                  Location{' '}
                  <Link className="link link-primary" to={venuePath(event.venue)}>
                    {event.venue.location_name || 'Virtual venue'}
                  </Link>
                </span>
              </h3>
              {event.venue.location_coords && (
                <>
                  <GoogleMap latitude={event.venue.location_coords.lat} longitude={event.venue.location_coords.lng} />
                  <ViewDirectionsButton
                    latitude={event.venue.location_coords.lat}
                    longitude={event.venue.location_coords.lng}
                  />
                </>
              )}
            </div>
          </div>
          {/* Event information — Starts/Ends are spelled out so the end date
              is never lost, even when both land on the same calendar day. */}
          {event.category && <span className="badge badge-ghost max-w-full truncate">{event.category}</span>}
          <p>
            <span className="font-medium">Starts</span> {formatDateLongAndTimeShort(event.starts_at)}
          </p>
          <p>
            <span className="font-medium">Ends</span> {formatDateLongAndTimeShort(event.ends_at)}
          </p>

          {/* Ticket purchase — availability comes from the event's ticket count */}
          <div className="card mt-4 bg-base-200">
            <div className="card-body">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="card-title">Tickets</h2>
                {remaining !== undefined && (
                  <span className={`badge ${remaining > 0 ? 'badge-primary' : 'badge-error'}`}>
                    {remaining > 0 ? `${remaining} of ${event.max_attendees} left` : 'Sold out'}
                  </span>
                )}
              </div>
              <p>{isFree ? 'Free' : `${formatMoney(event.ticket_price)} per ticket`}</p>

              {purchaseError && (
                <div role="alert" className="alert alert-error">
                  <span>{purchaseError}</span>
                </div>
              )}

              {user === null ? (
                <div role="alert" className="alert alert-warning">
                  <span>You need an account to purchase tickets.</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => login(`${window.location.origin}${eventPath(event)}`)}
                  >
                    Sign in to purchase tickets
                  </button>
                </div>
              ) : (
                <div className="flex flex-wrap items-end gap-4">
                  <label className="form-control w-full max-w-xs">
                    <span className="label pb-1">
                      <span className="label-text">Quantity</span>
                    </span>
                    <input
                      type="number"
                      min={1}
                      max={maxQuantity}
                      value={quantity}
                      onChange={(e) => setQuantity(Math.min(maxQuantity, Math.max(1, Number(e.target.value) || 1)))}
                      disabled={remaining === 0}
                      className="input input-bordered w-full"
                    />
                  </label>
                  <div className="card-actions justify-end">
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={checkout.isPending || remaining === 0}
                      onClick={() => void handlePurchase()}
                    >
                      {checkout.isPending ? <span className="loading loading-spinner" /> : null}
                      {isFree ? 'Get free tickets' : 'Continue to payment'}
                    </button>
                  </div>
                </div>
              )}

              {!isFree && (
                <p className="text-base-content/70 text-sm">
                  Payment is processed securely by Stripe. You will be redirected to complete your purchase.
                </p>
              )}
            </div>
          </div>
        </div>
      )}
    </PageLayout>
  );
}

/** Mirrors the loaded detail page (banner, two columns, tickets card) so
 * the layout is already in place when the event arrives. */
function EventDetailSkeleton() {
  return (
    <div className="mt-2" aria-live="polite">
      <span className="sr-only">Loading event...</span>
      <div aria-hidden="true">
        <figure>
          <div className="skeleton h-48 w-full rounded-none" />
        </figure>

        <div className="flex lg:flex-row flex-col mt-4 max-lg:gap-4">
          <div className="flex-1 space-y-4">
            <div className="skeleton h-7 w-28" />
            <div className="space-y-3">
              <div className="skeleton h-4 w-11/12" />
              <div className="skeleton h-4 w-5/6" />
              <div className="skeleton h-4 w-2/3" />
            </div>
          </div>
          <div className="flex-1 space-y-4">
            <div className="skeleton h-5 w-40" />
            <div className="skeleton h-8 w-64" />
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

        <div className="space-y-1">
          <div className="skeleton h-5 w-56" />
          <div className="skeleton h-5 w-44" />
        </div>

        <div className="card mt-4 bg-base-200">
          <div className="card-body">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="skeleton h-7 w-24" />
              <div className="skeleton h-6 w-32 rounded-selector" />
            </div>
            <div className="skeleton h-5 w-44" />
            <div className="flex flex-wrap items-end gap-4">
              <div className="w-full max-w-xs">
                <div className="skeleton mb-1 h-4 w-14" />
                <div className="skeleton h-10 w-full rounded-field" />
              </div>
              <div className="skeleton h-10 w-40 rounded-field" />
            </div>
            <div className="skeleton h-5 w-3/4" />
          </div>
        </div>
      </div>
    </div>
  );
}
