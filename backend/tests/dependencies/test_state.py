"""Tests for state, settings, and shared resource dependencies."""

from contextlib import AsyncExitStack, asynccontextmanager

import httpx2
import pytest
from fastapi import FastAPI, Request
from fastapi.datastructures import State

from quickticket.dependencies.state import (
    get_async_exit_stack,
    get_http_client,
    get_settings,
    get_state,
)


async def test_get_state(app: FastAPI, state: State) -> None:
    request = Request({"type": "http", "app": app})
    assert await get_state(request) is state


async def test_get_settings_without_app_factory(state: State) -> None:
    with pytest.raises(RuntimeError, match=r"app.state.settings not set"):
        await get_settings(state)


async def test_get_async_exit_stack(app: FastAPI, stack: AsyncExitStack) -> None:
    assert await get_async_exit_stack(app.state) is stack


async def test_get_http_client_closes_client() -> None:
    async with asynccontextmanager(get_http_client)() as client:
        assert isinstance(client, httpx2.AsyncClient)
        assert not client.is_closed

    assert client.is_closed
