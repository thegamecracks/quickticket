"""QuickTicket backend.

A FastAPI JSON API for selling event tickets.

:mod:`quickticket.app` is the composition root that assembles routers,
dependencies, middleware, and task dispatch from settings.

The subpackages separate ORM models, request dependencies, HTTP routes,
worker tasks, and email templates.

The CLI and worker reuse the same app factory so both processes share
dependency injection and resource lifetimes.

"""
