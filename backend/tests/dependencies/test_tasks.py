"""Guards for the autouse asynctasq fixtures.

These assert the mocked driver and dispatcher wiring in ``tests/fixtures/tasks.py``, which
keeps the suite from connecting a real driver or queue. See
``docs/testing.md``.
"""

from typing import cast
from unittest.mock import AsyncMock, MagicMock

from asynctasq import AsyncTasQIntegration, task
from fastapi import FastAPI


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
