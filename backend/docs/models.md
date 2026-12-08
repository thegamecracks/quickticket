# Models

SQLAlchemy ORM models and the request/response DTOs that mirror them.

## Nullable strings

Treat a nullable user-defined label as a code smell. Label columns such as
names, categories, and addresses are non-null strings defaulting to `''`; the
`str_*` column types in `models/types.py` already set that default. Carry the
same meaning through request and response models, so an omitted or blank label
is `''` rather than `null`.

Reserve nullable strings for values where a missing value must stay
distinguishable from an intentionally empty one, such as an unset OAuth token,
and explain that distinction where the column is declared.

## Deferred columns

`Event.tickets_sold` is a correlated `column_property` counting the event's
`Ticket` rows. It is declared `deferred=True, raiseload=True`: it is not
selected with the event, and reading it without an explicit `undefer` raises
instead of lazily querying from an async greenlet. Every query that orders,
filters, or serializes the counter must pass `undefer(Event.tickets_sold)`; the
event routes and the best-selling-events ranking both do.

Because the value comes from a subquery rather than a stored column, inserting
tickets does not invalidate an already-loaded counter. A route that issues
tickets and then returns the event must refresh the attribute or re-read the
event instead of assuming the loaded value changed.
