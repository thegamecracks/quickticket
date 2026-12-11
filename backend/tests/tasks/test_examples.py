"""Tests for the example background tasks."""

from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi_injectable import injectable_scope

from quickticket.models import EventID
from quickticket.tasks import example_task, example_task_sqlalchemy
from tests.dataset import Dataset
from tests.fixtures.dataset import DatasetLoader


@pytest.fixture(autouse=True)
def _register_app(app: FastAPI) -> None:
    """Register the app so injectable dependencies resolve."""


async def test_example_task_returns_its_argument() -> None:
    async with injectable_scope():
        result = await example_task(123).run()

    assert result == 123


async def test_example_task_sqlalchemy_returns_event_name(
    dataset: Dataset,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()
    event = dataset.events[0]

    async with injectable_scope():
        result = await example_task_sqlalchemy(event.id).run()

    assert result == event.display_name


async def test_example_task_sqlalchemy_ignores_unknown_event() -> None:
    async with injectable_scope():
        result = await example_task_sqlalchemy(EventID(UUID(int=0))).run()

    assert result is None
