# Database migrations

Changing a model requires a migration in the same change. `alembic/versions/`
is append-only once migrations may have been applied elsewhere: add a new
revision rather than editing an existing one.

Autogenerate diffs the live database, so regenerate from a clean one. The local
SQLite database is the default whenever `BACKEND__DB__URL` is unset:

```sh
unset BACKEND__DB__URL
rm quickticket.db
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "Describe the change"
```

Read the generated file top to bottom: it must contain only the changes your
model edits imply — no unrelated tables or columns — with any ambiguity Alembic
flagged resolved by hand.

## Renames

Autogenerate does not detect table or column renames: it emits a drop and a
create. Hand-write those with `op.rename_table()` and
`batch_op.alter_column(..., new_column_name=...)`, and rename the table's
constraints and indexes to the naming convention in
`src/quickticket/models/base.py`.

## Verify

`uv run alembic upgrade head` applies migrations; `uv run alembic downgrade -1`
reverts the latest one. After applying the migrations to a clean database, run
`uv run alembic check`: it must report "No new upgrade operations detected."
This compares the migrated schema with `Base.metadata`, catching a model change
with no migration and a migration whose names drifted from the models. Postgres
reports pre-existing JSON type differences, so run the check against the
default SQLite database.

Migration behavior tests live in `tests/alembic/` and run as part of the
normal suite; `uv run pytest tests/alembic` runs only those.

Background and the full walkthrough: [`README.md`](../../README.md#creating-migrations).
