# Python API reference

The backend's Python API, generated from docstrings in
[`backend/src/quickticket/`](https://github.com/thegamecracks/quickticket/tree/main/backend/src/quickticket).

Module docstrings explain why a module exists; contracts that span modules live
in [Backend architecture](../../architecture/backend.md). Migrations, the
built-in test frontend, and the Alembic environment are excluded here.

## Modules

- [Core](core.md) — application factory, settings, logging, CLI, worker, search client, and shared helpers.
- [Dependencies](dependencies.md) — request-scoped dependencies and shared services.
- [Models](models.md) — SQLAlchemy ORM models and shared column types.
- [Routers](routers.md) — HTTP and WebSocket route handlers.
- [Tasks](tasks.md) — background jobs executed by the worker.

## Package

::: quickticket
