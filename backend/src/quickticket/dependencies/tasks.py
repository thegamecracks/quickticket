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

    Failures are logged and dropped: the response has already been sent, so the
    request cannot fail, and the caller queued the task instead of waiting for
    the queue.

    """

    def __init__(self) -> None:
        self._on_success_queue: list[BaseTask] = []

    def on_success(self, task: BaseTask) -> None:
        """Queue a task to dispatch if the request finishes without raising."""
        self._on_success_queue.append(task)

    async def flush(self) -> None:
        """Dispatch every queued task in the order it was queued.

        The queue is cleared before dispatching, so a second flush dispatches
        nothing and a failed task cannot be dispatched twice.

        """
        pending = self._on_success_queue
        self._on_success_queue = []

        for task in pending:
            try:
                await task.dispatch()
            except Exception:
                log.exception("Failed to dispatch task %s", _task_label(task))


async def get_task_dispatcher() -> AsyncGenerator[TaskDispatcher]:
    """Yield a dispatcher whose queued tasks dispatch once the request succeeds.

    The flush sits after the ``yield`` rather than in a ``finally`` block, so a
    request that raises never reaches it: its queued tasks describe writes that
    were rolled back.

    """
    dispatcher = TaskDispatcher()
    yield dispatcher
    # Request-scoped, so this runs after the response is sent, by which point
    # the function-scoped session has committed.
    await dispatcher.flush()


TaskDispatcherDep = Annotated[TaskDispatcher, Depends(get_task_dispatcher, scope="request")]
