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
