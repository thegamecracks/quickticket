import { useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useGetPurchaseOrder } from '../../api';
import PageLayout from '../../components/PageLayout';
import { apiErrorStatus } from '../../lib/apiErrors';
import { eventPath } from '../../lib/entityPaths';
import { formatMoney } from '../../lib/general';
import { usePageTitle } from '../../lib/usePageTitle';

const POLL_INTERVAL_MS = 2000;
const MAX_POLL_ATTEMPTS = 30;

/**
 * The page Stripe redirects back to after payment. The order may still be
 * pending here: tickets are issued by the backend's Stripe webhook, not by
 * this page, so we poll the order until its status settles.
 */
export default function OrderConfirmationPage() {
  usePageTitle('Order Confirmation');
  const [searchParams] = useSearchParams();
  const orderId = searchParams.get('order_id');
  const eventId = searchParams.get('event_id');

  if (orderId === null || eventId === null) {
    return (
      <PageLayout title="Order Confirmation" back={{ to: '/events' }}>
        <div role="alert" className="alert alert-error">
          <span>Missing order or event ID.</span>
        </div>
      </PageLayout>
    );
  }

  return <OrderConfirmationView eventId={eventId} orderId={orderId} />;
}

/** Describe a failed order lookup in words the buyer can act on.
 * 401 means their session expired mid-payment, not that the order is gone. */
function confirmationErrorText(error: unknown): string {
  const status = apiErrorStatus(error);
  if (status === 401) return 'Your session expired. Please sign in again to see your order.';
  if (status === 403 || status === 404) return 'Order not found.';
  return 'Could not check your order status. Please refresh this page.';
}

function OrderConfirmationView({ eventId, orderId }: { eventId: string; orderId: string }) {
  const attempts = useRef(0);
  const [gaveUp, setGaveUp] = useState(false);
  const {
    data: order,
    isPending,
    isError,
    error,
  } = useGetPurchaseOrder(
    { eventId, orderId },
    {
      query: {
        retry: false,
        refetchInterval: (query) => {
          if (query.state.data?.status !== 'pending') return false;
          if (attempts.current >= MAX_POLL_ATTEMPTS) {
            setGaveUp(true);
            return false;
          }
          attempts.current += 1;
          return POLL_INTERVAL_MS;
        },
      },
    },
  );

  return (
    <PageLayout title="Order Confirmation" back={{ to: '/events' }}>
      {isPending && <OrderConfirmationSkeleton />}

      {isError && (
        <div role="alert" className="alert alert-error">
          <span>{confirmationErrorText(error)}</span>
        </div>
      )}

      {order?.status === 'completed' && (
        <div className="mt-2 space-y-4">
          <div role="alert" className="alert alert-success">
            <span>Your payment was successful and your tickets are ready!</span>
          </div>
          <div className="card bg-base-200">
            <div className="card-body">
              <h3 className="card-title">Order summary</h3>
              <p className="flex justify-between">
                <span>
                  {order.quantity} ticket{order.quantity > 1 ? 's' : ''}
                </span>
                <span>{formatMoney(order.amount_total)}</span>
              </p>
              <p className="text-base-content/70 text-sm">A copy of each ticket is saved to your account.</p>
              <div className="card-actions justify-end">
                <Link to="/myTickets" className="btn btn-primary">
                  View my tickets
                </Link>
                <Link to={eventPath({ id: order.event_id })} className="btn">
                  Back to event
                </Link>
              </div>
            </div>
          </div>
        </div>
      )}

      {order?.status === 'failed' && (
        <div role="alert" className="alert alert-error">
          <span>This order was not completed. If you were charged, you will be refunded.</span>
        </div>
      )}

      {order?.status === 'expired' && (
        <div role="alert" className="alert alert-warning">
          <span>The checkout session expired before payment completed.</span>
        </div>
      )}

      {order?.status === 'pending' && !isError && (
        <div className="mt-2 flex items-center gap-3">
          <span className="loading loading-spinner" />
          <p className="text-base-content/70">
            {gaveUp ? 'Your payment is still being processed. This can take a minute.' : 'Confirming your payment...'}
          </p>
          {gaveUp && (
            <Link to="/events" className="btn btn-sm">
              Continue
            </Link>
          )}
        </div>
      )}
    </PageLayout>
  );
}

/** Mirrors the settled page (success alert + order summary card) so the
 * confirmation keeps its shape while the order status resolves. */
function OrderConfirmationSkeleton() {
  return (
    <div className="mt-2 space-y-4" aria-live="polite">
      <span className="sr-only">Loading your order...</span>
      <div role="status" className="alert" aria-hidden="true">
        <div className="skeleton h-5 w-72" />
      </div>
      <div className="card bg-base-200" aria-hidden="true">
        <div className="card-body">
          <div className="skeleton h-7 w-40" />
          <div className="flex justify-between">
            <div className="skeleton h-5 w-24" />
            <div className="skeleton h-5 w-16" />
          </div>
          <div className="skeleton h-4 w-72" />
          <div className="card-actions justify-end">
            <div className="skeleton h-10 w-36 rounded-field" />
            <div className="skeleton h-10 w-28 rounded-field" />
          </div>
        </div>
      </div>
    </div>
  );
}
