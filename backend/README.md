# QuickTicket Backend

[![](https://img.shields.io/github/actions/workflow/status/thegamecracks/quickticket/backend-test.yml?style=flat-square&logo=fastapi&label=backend)](https://github.com/thegamecracks/quickticket/blob/main/backend)

- [QuickTicket Backend](#quickticket-backend)
  - [Prerequisites](#prerequisites)
  - [Quickstart (API documentation only)](#quickstart-api-documentation-only)
  - [Configuring an OpenID provider](#configuring-an-openid-provider)
  - [Configuring Stripe payments](#configuring-stripe-payments)
  - [Docker](#docker)
  - [Creating migrations](#creating-migrations)
  - [Running lints and formatting](#running-lints-and-formatting)
  - [Running tests](#running-tests)
  - [Running task queue](#running-task-queue)
  - [Resources](#resources)

## Prerequisites

This project requires Python 3.14+ and [uv](https://docs.astral.sh/uv/)
for local development, or [Docker](https://docs.docker.com/get-started/) / [Podman](https://podman.io/)
if you only need to host the backend.

To install uv:

```sh
# Linux:
curl -LsSf https://astral.sh/uv/install.sh | sh
# Windows:
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

## Quickstart (API documentation only)

Open a terminal and make sure you're in the backend directory. Even without any
settings configured, you can start the webserver and view the API documentation
at http://127.0.0.1:8000/docs (Swagger UI) or http://127.0.0.1:8000/api/redoc (ReDoc).

```sh
/        $ cd backend
/backend $ uv run fastapi dev
```

## Configuring an OpenID provider

To actually use the backend, you must configure a database and OpenID provider
for authentication. By default, a local quickticket.db file is used for the database.
Run the following command to create and migrate it to the latest database schema:

```sh
/backend $ uv run alembic upgrade head
```

Afterwards, you need an OAuth2 client from an OpenID provider such as
[Google](https://developers.google.com/identity/openid-connect/openid-connect#appsetup),
[Keycloak](https://www.keycloak.org/), or [Authentik](https://goauthentik.io/).
Make a [.env](https://github.com/thegamecracks/quickticket/blob/main/backend/.env.example)
file containing the client ID, secret, and the provider's auto-discovery URL:

```ini
BACKEND__OPENID__CLIENT_ID=qoBeV9VCmWs2plast4LX
BACKEND__OPENID__CLIENT_SECRET=my-very-long-secret
BACKEND__OPENID__DISCOVERY_URL=https://accounts.google.com/.well-known/openid-configuration
```

You can now start the webserver and use it from the frontend:

```sh
/backend $ uv run fastapi dev
```

## Configuring Stripe payments

Purchasing tickets runs through Stripe Checkout with webhook-driven
fulfillment; [docs/stripe.md](docs/stripe.md) covers configuration, local
development with the Stripe CLI, the request flow, capacity reservations, and
ticket cost allocation.

To enable payments locally, make a [.env](.env.example) file with a test mode
API key and the webhook signing secret printed by `stripe listen`:

```ini
BACKEND__STRIPE__API_KEY=sk_test_...
BACKEND__STRIPE__WEBHOOK_SECRET=whsec_...
```

## Configuring search

Event search runs through Meilisearch, which clients query directly: the
backend hands them its public URL and a search-only key. The backend also needs
the master key, because Meilisearch derives the search-only key's value from it:

```ini
BACKEND__SEARCH__URL=http://127.0.0.1:7700
BACKEND__SEARCH__PUBLIC_URL=http://127.0.0.1:7700
BACKEND__SEARCH__MASTER_API_KEY=SearchMasterAPIKey
```

Provision the key and the indexes once per Meilisearch instance:

```sh
/backend $ uv run quickticket search init-key
/backend $ uv run quickticket search init-indexes
```

Both commands reconcile, so re-running them is safe; Docker Compose runs both
in its `search-init` service. `uv run quickticket search reindex` rebuilds the
`events` index from the database, which is needed after writing events directly
rather than through the API.

[docs/search.md](docs/search.md) covers the modules, the key, and the indexing
policies; [../docs/architecture/search.md](../docs/architecture/search.md)
covers the data flows and deployment. Without these settings the API still
serves events, and the frontend falls back to the plain event list.

## Docker

Using Docker or Podman, you can run the backend with additional services including
Redis and PostgreSQL. To do this, create a [.env](https://github.com/thegamecracks/quickticket/blob/main/backend/.env.example)
file if you haven't already, and adjust any passwords in [compose.yaml](https://github.com/thegamecracks/quickticket/blob/main/backend/compose.yaml)
if desired.

```sh
/backend $ docker compose up
# With Podman:
/backend $ podman compose up
```

## Creating migrations

When updating SQLAlchemy models, you can auto-generate a new migration with Alembic
like so:

```sh
/backend $ uv run alembic upgrade head  # ensure database is up to date
/backend $ uv run alembic revision --autogenerate -m "Add table.xyz columns"
```

Make sure to set a suitable message and check the resulting migration file
before committing. **Seriously, check.** Auto-generated migrations are
unreliable since it relies on introspecting the live database schema configured
in settings. This can result in unwanted objects if a previous upgrade failed
or the database schema was modified by hand. Sometimes Alembic will also ask
for manual adjustments inside the file if it cannot unambiguously generate
the migration.

For a clean slate, you can set a local database driver like SQLite (the default)
and re-create the entire database before generating your migration:

```sh
/backend $ unset BACKEND__DB__URL  # or export `sqlite+aiosqlite:///quickticket.db`
/backend $ rm quickticket.db
/backend $ uv run alembic upgrade head
/backend $ uv run alembic revision --autogenerate -m "Add table.xyz columns"
```

If you are confident with your migration script, you can apply your migration
to the database:

```sh
/backend $ uv run alembic upgrade head
```

If you need to revert this migration, run `uv run alembic downgrade -1` to downgrade
the database schema, and then remove your old migration script.
If this fails, you can delete the database and regenerate it with
`uv run alembic upgrade head`.

## Running lints and formatting

```sh
/backend $ uv run ruff check --fix
/backend $ uv run ruff format
```

## Running tests

```sh
/backend $ uv run pytest
# Measure code coverage:
/backend $ uv run pytest
/backend $ uv run coverage report
/backend $ uv run coverage html  # produces htmlcov/index.html
```

## Running task queue

Background tasks are enqueued to [AsyncTasQ](https://github.com/adamrefaey/asynctasq)
which requires a driver configured in your [.env](https://github.com/thegamecracks/quickticket/blob/main/backend/.env.example)
file, e.g. Redis. Without it, some routes may fail if they require submitting tasks.

Once configured, to run a worker process for executing tasks:

```sh
uv run quickticket worker
```

Alternatively, you can use [Docker Compose](#docker) which runs a worker for you.

## Resources

|                                                                                                 Libraries | Descriptions                      |
| --------------------------------------------------------------------------------------------------------: | :-------------------------------- |
|                                                          [aiosmtplib](https://aiosmtplib.readthedocs.io/) | Async SMTP client                 |
|                                                     [aiosqlite](https://aiosqlite.omnilib.dev/en/stable/) | SQLite driver                     |
|                                            [alembic](https://alembic.sqlalchemy.org/en/latest/index.html) | Database migrations               |
|                                                                    [anyio](https://anyio.readthedocs.io/) | Async I/O primitives              |
|                                          [asgi-lifespan](https://github.com/florimondmanca/asgi-lifespan) | ASGI lifespan controller          |
|                                                      [asynctasq](https://github.com/adamrefaey/asynctasq) | Task queue                        |
|                                                  [authlib](https://docs.authlib.org/en/latest/index.html) | OAuth2 client                     |
|                                                     [Babel](https://babel.pocoo.org/en/latest/index.html) | i18n and L10n                     |
|                                                     [click](https://click.palletsprojects.com/en/stable/) | CLI toolkit                       |
|                                                    [coverage](https://coverage.readthedocs.io/en/latest/) | Code coverage                     |
|                                                                  [fastapi](https://fastapi.tiangolo.com/) | HTTP API framework                |
|                      [fastapi-injectable](https://fastapi-injectable.readthedocs.io/en/latest/index.html) | Reusable DI                       |
|                                                   [httpx2](https://pydantic.dev/docs/httpx2/get-started/) | HTTP client                       |
|                                                    [jinja2](https://jinja.palletsprojects.com/en/stable/) | Template engine                   |
|                                                         [joserfc](https://jose.authlib.org/en/guide/jwt/) | JWT parsing and validation        |
|                                                        [limits](https://limits.readthedocs.io/en/stable/) | ratelimiter                       |
|                                 [meilisearch-python-sdk](https://meilisearch-python-sdk.paulsanders.dev/) | Meilisearch SDK                   |
|                                                    [obstore](https://developmentseed.org/obstore/latest/) | S3 client                         |
|                                                        [pillow](https://pillow.readthedocs.io/en/stable/) | Image manipulation                |
|                                                         [psycopg](https://www.psycopg.org/psycopg3/docs/) | PostgreSQL driver                 |
|                                      [pydantic](https://pydantic.dev/docs/validation/latest/get-started/) | Data validation and serialization |
|                                  [pydantic-extra-types](https://github.com/pydantic/pydantic-extra-types) | Extra validation                  |
|              [pydantic-settings](https://pydantic.dev/docs/validation/latest/concepts/pydantic_settings/) | Settings management               |
| [pyinstrument](https://pyinstrument.readthedocs.io/en/latest/guide.html#profile-a-web-request-in-fastapi) | Sampling profiler                 |
|                                                              [pytest](https://docs.pytest.org/en/stable/) | Test framework                    |
|                                                [pytest-cov](https://pytest-cov.readthedocs.io/en/latest/) | Pytest coverage plugin            |
|                                            [pytest-xdist](https://pytest-xdist.readthedocs.io/en/latest/) | Pytest parallel execution         |
|                                           [redis](https://redis.io/docs/latest/develop/clients/redis-py/) | Redis client                      |
|                                                            [rich](https://rich.readthedocs.io/en/stable/) | Rich text formatting              |
|                                                                      [ruff](https://docs.astral.sh/ruff/) | Lint and format                   |
|                                                          [sqlalchemy](https://docs.sqlalchemy.org/en/21/) | Database engine and ORM           |
|                                            [starlette-csrf](https://github.com/frankie567/starlette-csrf) | CSRF double submit cookies        |
|                      [starlette-securecookies](https://github.com/thearchitector/starlette-securecookies) | Cookie encryption                 |
|                                                         [stripe](https://github.com/stripe/stripe-python) | Stripe API client                 |
|                                            [time-machine](https://time-machine.readthedocs.io/en/latest/) | Datetime mocks                    |
|                                                                          [ty](https://docs.astral.sh/ty/) | Type checker                      |
|                                                                      [tzdata](https://tzdata.python.org/) | IANA timezones                    |
|                                                                           [uvicorn](https://uvicorn.dev/) | ASGI webserver                    |

|                                                         Services | Descriptions        |
| ---------------------------------------------------------------: | :------------------ |
|                     [Garage S3](https://garagehq.deuxfleurs.fr/) | Self-hosted S3      |
|                      [Keycloak](https://www.keycloak.org/guides) | OpenID provider     |
| [PostgreSQL](https://www.postgresql.org/docs/current/index.html) | Relational database |
|                   [Redis](https://redis.io/docs/latest/develop/) | Key-value store     |
