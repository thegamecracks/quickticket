# Stripe payments

Purchasing tickets uses [Stripe Checkout](https://docs.stripe.com/payments/checkout)
with webhook-driven fulfillment: the backend creates a checkout session, the
SPA redirects the buyer to Stripe's hosted page, and Stripe calls
`POST /api/webhooks/stripe` when payment succeeds, which issues the order's
tickets. The frontend collects nothing itself, so no Stripe client library
exists in the browser. The decision record for this design is
[ADR 0005](../../docs/adr/0005-stripe-checkout-and-webhook-fulfillment.md); the
vocabulary lives in the [glossary](../../GLOSSARY.md) under _purchase order_.

## Configuration

Make a [`.env`](../.env.example) file containing a test mode API key and a
webhook signing secret:

```ini
BACKEND__STRIPE__API_KEY=sk_test_...
BACKEND__STRIPE__WEBHOOK_SECRET=whsec_...
```

Without `BACKEND__STRIPE__API_KEY`, payments are not configured: the checkout
routes return 503 while the rest of the app runs. Prefer a restricted key
(`rk_` prefix) with the minimum permissions needed. Without
`BACKEND__STRIPE__WEBHOOK_SECRET`, checkout sessions can still be created, but
every webhook is rejected with 400.

Free events are purchased the same way, as
[no-cost orders](https://docs.stripe.com/payments/checkout/no-cost-orders): the
session uses a `unit_amount` of 0, collects no payment method, and still
completes through the webhook so every purchase is tracked identically.

## Local development with the Stripe CLI

[Install the Stripe CLI](https://docs.stripe.com/cli), log in, and forward
webhooks to the backend:

```sh
$ stripe login
$ stripe listen --forward-to 127.0.0.1:8000/api/webhooks/stripe
```

`stripe listen` prints a signing secret; put it in `.env` as
`BACKEND__STRIPE__WEBHOOK_SECRET` and restart the backend. Keep the forwarder
running while testing: it is the only thing that turns payments into tickets.

To exercise the full flow, buy through the frontend with a
[test card](https://docs.stripe.com/testing) such as 4242 4242 4242 4242, then
watch the forwarder print `checkout.session.completed [200]` and the backend
log `Order <uuid> completed with N ticket(s)`. The tickets should appear under
My Tickets.

`stripe trigger checkout.session.completed` only exercises the signature path:
the triggered session does not exist in the database, so the backend logs
`No purchase order found` and fulfills nothing. To replay a real event after a
failure, use `stripe events resend <event_id>`.

## How a purchase flows

`POST /api/events/{event_id}/checkout` validates availability, inserts a
pending `purchase_order` that reserves capacity, creates the Stripe Checkout
Session carrying the order's ID in `client_reference_id` and `metadata`, and
returns the session URL with a `Location` header pointing at the order. The
success and cancel URLs are built from the caller's `redirect_uri`.

Fulfillment happens only in the webhook handler, which is exempt from CSRF
because it authenticates by Stripe's signature rather than session cookies.
The route verifies the signature, normalizes the SDK event, and hands every
`checkout.session.*` event to `payments.handle_checkout_session_event`, which
owns the event-type dispatch: completion types (gated on the session's payment
status, so delayed-notification methods fulfill only once their payment
actually succeeds), and the failed/expired transitions. An order paid but no
longer seatable is refunded through Stripe with an idempotency key of
`refund-{order id}`, making retries safe.

The success page the buyer returns to only polls
`GET /api/events/{event_id}/purchase-orders/{order_id}`, because buyers are
not guaranteed to return and a poll-triggered fulfillment would race the
webhook.

## Receipt emails

Fulfilling an order queues one `send_ticket_receipt(ticket_id)` task per issued
ticket on the request's `TaskDispatcher`, which hands them to the queue when
the webhook request's dependency scope tears down: after the response is sent
and after the transaction has committed. A receipt task therefore never reads a
ticket a rollback removed. A replayed webhook finds the order already completed
and queues nothing, so Stripe's retries cannot mail the buyer twice.

Dispatch is at-most-once. A task the queue rejects is logged and dropped,
because the webhook has already returned 200 and cannot fail; Stripe will not
resend that event, so the receipt is lost. The queue's own retry policy covers
a send that fails after the task was queued.

## Capacity and reservations

A pending order reserves capacity while its checkout session awaits payment;
completed orders are counted through their issued tickets. Reservations stop
counting once the session's expiry (30 minutes) passes, even if the expiry
webhook was never delivered, so a lost webhook cannot permanently shrink an
event's availability.

The checkout route takes the event's row lock (`FOR UPDATE`) before checking
availability, so concurrent buyers serialize and the loser gets 409. The
fulfillment path re-checks capacity under the same lock: a paid order outranks
unpaid reservations, and a later-paid order that no longer fits is the one
refunded.

## Ticket cost allocation

Ticket costs are allocated from the amount actually charged, never by
independent per-ticket rounding. An order total that does not divide evenly by
its quantity (a discount or tax makes it non-divisible) leaves up to
`quantity - 1` cents over; those cents are spread one each across the first
tickets, so the tickets always sum to the order total. This is the largest
remainder method: rounding to a document total rather than per line keeps
refunds and revenue reports reconcilable with what Stripe charged, at the cost
of one ticket showing a cent more than its neighbour. Billing systems do the
same; see Stripe's [tax calculation](https://docs.stripe.com/tax/calculating)
("allocates the rounded tax total back to each line item") and Zuora's
[split invoices](https://docs.zuora.com/en/zuora-billing/bill-your-customer/invoice-management/split-invoices/split-invoices-overview)
("uses the Largest Remainder algorithm... while maintaining exact totals").

## Known gaps

- A paid purchase order whose webhook never arrives stays pending and never
  issues its tickets, because only the webhook fulfills. A sync endpoint that
  asks Stripe for the session status would self-heal this.
- Pending purchase orders whose expiry webhook is lost keep their `pending`
  status in the database forever; they stop reserving capacity after the
  session expiry, but nothing transitions the rows themselves.
- A receipt whose dispatch fails is lost: the webhook already returned 200, so
  Stripe does not resend, and the dispatcher only logs the failure. At-least-once
  delivery needs the dispatch recorded with the order, plus a replay path that
  re-queues receipts the buyer never received.
