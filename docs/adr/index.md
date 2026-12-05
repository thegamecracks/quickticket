# Architecture decisions

Architectural decisions with meaningful trade-offs are recorded here. Each ADR
describes the context, the decision, and its consequences.

| ADR                                                     | Decision                                                      |
| ------------------------------------------------------- | ------------------------------------------------------------- |
| [0001](0001-backend-for-frontend-auth.md)               | Backend-for-frontend authentication                           |
| [0002](0002-sqlite-and-postgres.md)                     | Support SQLite and PostgreSQL with one model layer            |
| [0003](0003-asynctasq-and-fastapi-injectable.md)        | Run background tasks through AsyncTasQ and fastapi-injectable |
| [0004](0004-content-addressed-image-storage.md)         | Content-addressed image storage                               |
| [0005](0005-stripe-checkout-and-webhook-fulfillment.md) | Stripe-hosted checkout with webhook fulfillment               |
| [0006](0006-meilisearch-for-search.md)                  | Meilisearch for search                                        |

Add the next ADR as `NNNN-short-title.md` and link it here.
