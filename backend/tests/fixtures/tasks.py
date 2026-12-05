"""Fixtures that keep the task queue out of the test suite."""

from functools import partial
from unittest.mock import AsyncMock, MagicMock

import pytest
from asynctasq import AsyncTasQIntegration

__all__ = (
    "asynctasq_dispatcher",
    "asynctasq_driver",
)


@pytest.fixture(autouse=True)
def asynctasq_dispatcher(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Replace the dispatcher so no test dispatches to a real queue."""
    # https://github.com/adamrefaey/asynctasq/blob/ac6ca93cd2f04b1e03815c01ccf0404a11a6f773/tests/unit/tasks/types/test_function_task.py#L281-L301
    mock_dispatcher = AsyncMock()  # Dispatcher
    mock_dispatcher.dispatch = AsyncMock(return_value="task-id-123")
    monkeypatch.setattr("asynctasq.core.dispatcher.get_dispatcher", lambda *_: mock_dispatcher)
    return mock_dispatcher


@pytest.fixture(autouse=True)
def asynctasq_driver(
    monkeypatch: pytest.MonkeyPatch,
    asynctasq_dispatcher: AsyncMock,
) -> MagicMock:
    """Replace the driver; without it the app lifespan connects a real one."""
    # https://github.com/adamrefaey/asynctasq/blob/ac6ca93cd2f04b1e03815c01ccf0404a11a6f773/tests/unit/integrations/test_fastapi.py#L21-L27
    mock_driver = MagicMock()  # BaseDriver
    mock_driver.connect = AsyncMock()
    mock_driver.disconnect = AsyncMock()
    integration = partial(AsyncTasQIntegration, driver=mock_driver)
    monkeypatch.setattr("quickticket.app.AsyncTasQIntegration", integration)
    monkeypatch.setattr(
        "asynctasq.integrations.fastapi.Dispatcher",
        lambda driver: asynctasq_dispatcher,
    )
    asynctasq_dispatcher.driver = mock_driver
    return mock_driver
