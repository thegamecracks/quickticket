# QuickTicket Backend

Python 3.14 + FastAPI JSON API in `src/quickticket/`, tooled with `uv`.

## Verify before you finish

```sh
uv run ruff check --fix        # lints
uv run ruff format             # style
uv run ty check                # type check
uv run coverage run -m pytest  # tests
```

`uv run coverage report --skip-covered --skip-empty --show-missing` adds missed
line numbers.

## Layout

`src/quickticket/`:

- `routers/` — thin handlers: business logic in dedicated modules or
  dependencies, request/response shapes via Pydantic models.
- `dependencies/` — DI: db, cache, cookies, models, ratelimits, state, auth.
- `models/` — SQLAlchemy ORM: base, events, organizations, storage,
  tickets, users, venues, money.
- `tasks/` — functions delegated to worker processes; `alembic/` — migrations;
  `settings.py` (`BACKEND__*` envvars), `cli.py`, `worker.py`, `app.py`.
- `frontend/` — throwaway page for testing auth; real frontend work belongs in
  `../frontend/`.

`tests/` mirrors `src/`: `src/quickticket/models/types.py` →
`tests/models/test_types.py`.

## Conventions

Docstrings are Sphinx-style: a one-line summary, a blank line, prose saying why
the code exists, then the fields.

```python
def create_banner_routes[T: BannerEntity](
    entity_cls: type[T],
    *,
    get_organization_id: Callable[[T], OrganizationID],
) -> APIRouter:
    """Create a router for modifying an entity's banner.

    :param entity_cls:
        The entity class to add routes for. Must inherit from :class:`Base`.
    :param get_organization_id: The function to get the entity's organization.
    :returns: A router serving the entity's banner routes.
    :raises HTTPException: If the entity does not exist.
    """
```

## Deeper docs

- Cross-module architecture and known gaps → [`../docs/architecture/backend.md`](../docs/architecture/backend.md).
- Changing a model or its request/response DTOs → [`docs/models.md`](docs/models.md).
- Writing a migration → [`docs/migrations.md`](docs/migrations.md).
- Touching search, its API keys, or Meilisearch → [`docs/search.md`](docs/search.md).
- Planning, writing, or debugging tests → [`docs/testing.md`](docs/testing.md).
- Writing a dependency → [`docs/dependencies.md`](docs/dependencies.md).
- Running the app, SQLite/OpenID setup, Docker, worker → [`README.md`](README.md).

## Library docs

- uv: https://docs.astral.sh/uv/llms.txt
- ruff: https://docs.astral.sh/ruff/llms.txt
- ty: https://docs.astral.sh/ty/llms.txt
- Pydantic: https://docs.pydantic.dev/llms.txt
- SQLAlchemy: https://docs.sqlalchemy.org/llms.txt
- Alembic: https://alembic.sqlalchemy.org/llms.txt
- Authlib: https://authlib.org/llms.txt
- Meilisearch: https://www.meilisearch.com/docs/llms.txt
- Other libraries: [README.md#resources](README.md#resources)
