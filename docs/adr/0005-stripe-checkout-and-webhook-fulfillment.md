# Stripe-hosted checkout with webhook fulfillment

Ticket purchases use Stripe Checkout, hosted entirely on Stripe's side. The
backend inserts a pending `purchase_order` that reserves capacity, creates a
Stripe Checkout Session carrying the order's ID in `client_reference_id` and
`metadata`, and returns the session URL; the SPA redirects the buyer there and
never touches card data, so no Stripe client library exists in the frontend.
Free events buy the same way, as no-cost sessions with `unit_amount` 0, so
every purchase, paid or free, is tracked identically in Stripe.

Fulfillment happens only in the webhook handler for
`checkout.session.completed` (plus the async-payment and expired/failed
variants), which verifies Stripe's signature, matches the session back to the
order by `stripe_session_id`, and issues tickets as a row-locked, idempotent
status transition. The page the buyer returns to only polls the order:
buyers are not guaranteed to come back, and a poll-triggered fulfillment would
race the webhook.

## Consequences

- Orders stay pending until Stripe confirms payment. A pending order reserves
  capacity for at most the 30-minute session expiry: the availability query
  ignores older pendings, so a lost expiry webhook cannot permanently shrink
  an event's capacity.
- A paid order whose webhook never arrives never issues its tickets, because
  nothing but the webhook fulfills. A sync endpoint the success page could
  call is the documented follow-up.
- Failure paths (oversell, amount mismatch) mark the order failed and refund
  through Stripe with an idempotency key, so webhook retries cannot
  double-refund.
- The webhook route is exempt from CSRF because it authenticates by Stripe's
  signature rather than session cookies.
- Without Stripe configured the payments routes return 503 and the site
  otherwise works; there is no offline payment path.
