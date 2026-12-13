"""Guards for the autouse asynctasq fixtures, and the task dispatcher.

These assert the mocked driver and dispatcher wiring in ``tests/fixtures/tasks.py``, which
keeps the suite from connecting a real driver or queue, and the queuing and flushing rules
of :class:`~quickticket.dependencies.tasks.TaskDispatcher`. See ``docs/testing.md``.
"""

import logging
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from asynctasq import AsyncTasQIntegration, FunctionTask, task
from fastapi import FastAPI

from quickticket.dependencies.tasks import TaskDispatcher, get_task_dispatcher


@task
async def record(value: str) -> None: ...


def dispatched_values(dispatcher: AsyncMock) -> list[str]:
    """Return the ``value`` of every task the dispatcher handed to the queue."""
    values = []
    for call in dispatcher.dispatch.call_args_list:
        queued = call.args[0]
        assert isinstance(queued, FunctionTask)
        (value,) = queued.args
        assert isinstance(value, str)
        values.append(value)
    return values


async def _assert_dispatch_reaches_mock(dispatcher: AsyncMock) -> None:
    """Assert a dispatched task is handed to ``dispatcher``, not a real queue."""

    @task
    async def my_task(x: int) -> None: ...

    await my_task(123).dispatch()

    dispatcher.dispatch.assert_called_once()


async def test_asynctasq_mock_dispatcher(asynctasq_dispatcher: AsyncMock) -> None:
    await _assert_dispatch_reaches_mock(asynctasq_dispatcher)


async def test_asynctasq_mock_integration(
    app: FastAPI,
    asynctasq_dispatcher: AsyncMock,
    asynctasq_driver: MagicMock,
) -> None:
    asynctasq_driver.connect.assert_called_once()

    integration = cast(AsyncTasQIntegration, app.state.asynctasq)
    assert integration.get_dispatcher() is asynctasq_dispatcher
    assert integration.get_driver() is asynctasq_driver

    # The app's lifespan does not replace the mocked dispatcher.
    await _assert_dispatch_reaches_mock(asynctasq_dispatcher)


async def test_flush_dispatches_queued_tasks_in_order(
    asynctasq_dispatcher: AsyncMock,
) -> None:
    dispatcher = TaskDispatcher()
    dispatcher.on_success(record("first"))
    dispatcher.on_success(record("second"))

    await dispatcher.flush()

    assert dispatched_values(asynctasq_dispatcher) == ["first", "second"]


async def test_flush_dispatches_nothing_twice(asynctasq_dispatcher: AsyncMock) -> None:
    dispatcher = TaskDispatcher()
    dispatcher.on_success(record("first"))

    await dispatcher.flush()
    await dispatcher.flush()

    assert dispatched_values(asynctasq_dispatcher) == ["first"]


async def test_flush_keeps_dispatching_after_a_failure(
    asynctasq_dispatcher: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One task the queue rejects must not suppress the ones behind it."""
    asynctasq_dispatcher.dispatch.side_effect = [RuntimeError("queue down"), "task-id-123"]
    dispatcher = TaskDispatcher()
    dispatcher.on_success(record("first"))
    dispatcher.on_success(record("second"))

    with caplog.at_level(logging.ERROR):
        await dispatcher.flush()

    assert dispatched_values(asynctasq_dispatcher) == ["first", "second"]
    assert "record('first')" in caplog.text


async def test_flush_dispatches_always_queued_tasks_first(
    asynctasq_dispatcher: AsyncMock,
) -> None:
    dispatcher = TaskDispatcher()
    dispatcher.on_success(record("receipt"))
    dispatcher.always(record("sync"))

    await dispatcher.flush()

    assert dispatched_values(asynctasq_dispatcher) == ["sync", "receipt"]


async def test_flush_always_dispatches_only_always_queued_tasks(
    asynctasq_dispatcher: AsyncMock,
) -> None:
    dispatcher = TaskDispatcher()
    dispatcher.always(record("sync"))
    dispatcher.on_success(record("receipt"))

    await dispatcher.flush_always()

    assert dispatched_values(asynctasq_dispatcher) == ["sync"]


async def test_request_dispatches_its_queued_tasks(
    asynctasq_dispatcher: AsyncMock,
) -> None:
    dependency = get_task_dispatcher()
    dispatcher = await anext(dependency)
    dispatcher.on_success(record("receipt"))
    dispatcher.always(record("sync"))

    # Resuming past the yield is how a successful request finishes.
    with pytest.raises(StopAsyncIteration):
        await anext(dependency)

    assert dispatched_values(asynctasq_dispatcher) == ["sync", "receipt"]


async def test_failed_request_dispatches_only_always_queued_tasks(
    asynctasq_dispatcher: AsyncMock,
) -> None:
    """A rolled-back request undoes the receipt, but not the search sync."""
    dependency = get_task_dispatcher()
    dispatcher = await anext(dependency)
    dispatcher.always(record("sync"))
    dispatcher.on_success(record("receipt"))

    with pytest.raises(RuntimeError, match="rolled back"):
        await dependency.athrow(RuntimeError("rolled back"))

    assert dispatched_values(asynctasq_dispatcher) == ["sync"]
