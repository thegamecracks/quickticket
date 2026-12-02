# Run background tasks through asynctasq and fastapi-injectable

Background work uses asynctasq for queueing and fastapi-injectable so tasks can
reuse the same dependency graph as HTTP routes. A worker boots the full app
through its factory with `LifespanManager`, installs an `AsyncTasQ` driver and
worker, and wraps each task execution in `injectable_scope()` so dependency
cleanup happens per task. Task arguments are IDs, not ORM objects, so tasks
re-read current state and remain idempotent under retries and concurrent
execution.

## Consequences

- The worker carries the app's state, settings, database, cache, and object
  store rather than a separate, smaller dependency graph.
- The worker intends to use `NullPool` and `pool_pre_ping` for long-lived and
  forked processes, but the current engine-factory rebinding does not reach the
  already-created `AsyncEngineDep`; this is recorded as a known gap in the
  architecture notes.
- asynctasq's SQLAlchemy ORM hook needs a session factory on `Base`. The ORM
  models are also dataclasses, so msgspec may serialize a model by its
  attributes before asynctasq can serialize it by primary key. Passing IDs
  avoids relying on that hook for task arguments.
- Tests must replace both the dispatcher and the driver; otherwise the app
  lifespan would connect to a real queue.
