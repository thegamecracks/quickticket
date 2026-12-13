"""Request-scoped dispatching of background tasks.

Tasks are queued during a request and handed to the queue when the request's
dependency scope tears down. That teardown runs after the response is sent and
after the function-scoped session has committed, so a task that re-reads what
the request wrote never races the transaction that wrote it.

"""

import logging
from collections.abc import AsyncGenerator
from typing import Annotated

from asynctasq import BaseTask, FunctionTask
from fastapi import Depends

__all__ = (
    "TaskDispatcher",
    "TaskDispatcherDep",
    "get_task_dispatcher",
)

log = logging.getLogger(__name__)


def _task_label(task: BaseTask) -> str:
    """Return a task's name and arguments for a log message."""
    if not isinstance(task, FunctionTask):
        return type(task).__name__

    arguments = [*map(repr, task.args)]
    arguments.extend(f"{name}={value!r}" for name, value in task.kwargs.items())
    name = getattr(task.func, "__qualname__", type(task).__name__)
    return f"{name}({', '.join(arguments)})"


class TaskDispatcher:
    """Collects the tasks a request queues and dispatches them on teardown.

    Two guarantees are available. :meth:`always` dispatches whether or not the
    request succeeded, for work that is safe to redo and whose loss is not felt
    immediately: the task re-reads the database, so redoing it after a rollback
    converges. :meth:`on_success` dispatches only when the request finished
    without raising, for work that describes what the rollback would remove.

    Failures are logged and dropped: the response has already been sent, so the
    request cannot fail, and the caller queued the task instead of waiting for
    the queue.

    """

    def __init__(self) -> None:
        self._on_success_queue: list[BaseTask] = []
        self._always_queue: list[BaseTask] = []

    def on_success(self, task: BaseTask) -> None:
        """Queue a task to dispatch if the request finishes without raising."""
        self._on_success_queue.append(task)

    def always(self, task: BaseTask) -> None:
        """Queue a task to dispatch however the request finishes."""
        self._always_queue.append(task)

    async def flush(self) -> None:
        """Dispatch every queued task, always-queued ones first.

        Both queues are cleared before dispatching, so a second flush dispatches
        nothing and a failed task cannot be dispatched twice.

        """
        pending = [*self._always_queue, *self._on_success_queue]
        self._always_queue = []
        self._on_success_queue = []
        await self._dispatch(pending)

    async def flush_always(self) -> None:
        """Dispatch the always-queued tasks and drop those queued for success."""
        pending = self._always_queue
        self._always_queue = []
        self._on_success_queue = []
        await self._dispatch(pending)

    async def _dispatch(self, tasks: list[BaseTask]) -> None:
        for task in tasks:
            try:
                await task.dispatch()
            except Exception:
                log.exception("Failed to dispatch task %s", _task_label(task))


async def get_task_dispatcher() -> AsyncGenerator[TaskDispatcher]:
    """Yield a dispatcher whose queued tasks leave once the request's scope ends.

    The flush sits outside a ``finally`` block so that a request which raised
    dispatches only what was queued with :meth:`TaskDispatcher.always`.

    """
    dispatcher = TaskDispatcher()
    try:
        yield dispatcher
    except Exception:
        # The request failed and its transaction rolled back. Work queued with
        # ``always()`` re-reads the database when it runs, so dispatching it
        # anyway converges; work queued for success describes what was undone.
        await dispatcher.flush_always()
        raise
    else:
        # Request-scoped, so this runs after the response is sent, by which
        # point the function-scoped session has committed.
        await dispatcher.flush()


TaskDispatcherDep = Annotated[TaskDispatcher, Depends(get_task_dispatcher, scope="request")]
