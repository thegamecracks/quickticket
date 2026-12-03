"""Dependencies exposing app state, settings, and shared resources."""

import logging
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack
from typing import Annotated, cast

import httpx2
from fastapi import Depends, FastAPI, Request
from fastapi.datastructures import State

from quickticket.settings import Settings

__all__ = (
    "AsyncExitStackDep",
    "HTTPClientDep",
    "SettingsDep",
    "StateDep",
    "get_async_exit_stack",
    "get_http_client",
    "get_settings",
    "get_state",
)

log = logging.getLogger(__name__)


async def get_state(request: Request) -> State:
    return cast(FastAPI, request.app).state


async def get_settings(state: StateDep) -> Settings:
    """Return the settings stored by ``create_app_from_settings()``."""
    settings = cast(Settings | None, getattr(state, "settings", None))
    if settings is None:
        raise RuntimeError("app.state.settings not set; did this app skip the settings factory?")
    return settings


async def get_async_exit_stack(state: StateDep) -> AsyncExitStack:
    return cast(AsyncExitStack, state.stack)  # set in lifespan function


async def get_http_client() -> AsyncGenerator[httpx2.AsyncClient]:
    async with httpx2.AsyncClient() as client:
        yield client


AsyncExitStackDep = Annotated[AsyncExitStack, Depends(get_async_exit_stack)]
HTTPClientDep = Annotated[httpx2.AsyncClient, Depends(get_http_client)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
StateDep = Annotated[State, Depends(get_state)]
