# Support SQLite and PostgreSQL with one model layer

QuickTicket runs on SQLite by default for local development and on PostgreSQL
for deployment. The models use dialect-aware custom types so the same mappings
work on both: `JSONB` on PostgreSQL and `JSON` on SQLite for `Money` and
`Point`, timezone-aware datetimes stored as naive UTC, and UUIDv7 primary keys
generated in Python with a PostgreSQL server default added by a compiler hook.

## Consequences

- SQLite needs a connection factory that enables foreign keys and WAL mode;
  without it, the database silently ignores the cascades the models rely on.
- SQL that is valid on SQLite is not always valid on PostgreSQL. In particular,
  an `IntFlag` bitwise result must be compared to a value before it is used as a
  boolean expression.
- The test suite runs against SQLite, so PostgreSQL-only failures can escape it.
  When a change touches SQL, check the generated expression or run it against
  PostgreSQL as well.
- Alembic autogenerates from the live database, so migrations must be generated
  from a clean database and reviewed for dialect-specific drift.
