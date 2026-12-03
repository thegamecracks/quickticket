"""Dependencies that assemble request state and shared services.

This package exposes the database session, cache, cookie session, object store,
rate limiting, SMTP sender, image service, and authorization controllers.

Services that live for the whole app are created once, cached on ``app.state``,
and cleaned up through the app's exit stack, so resolving a dependency per
request does not recreate them.

"""
