"""Fixtures for replacing the app's outbound HTTP client with a mock transport."""

from collections.abc import AsyncGenerator, Callable

import httpx2
import pytest
from fastapi import FastAPI

from quickticket.dependencies.state import get_http_client

__all__ = (
    "HttpHandler",
    "MockTransport",
    "mock_http_client",
)

HttpHandler = Callable[[httpx2.Request], httpx2.Response]
"""A handler for a MockTransport-backed HTTP client."""

MockTransport = Callable[[HttpHandler], list[httpx2.Request]]
"""Replace the app's HTTP client with a MockTransport handler."""


@pytest.fixture
def mock_http_client(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> MockTransport:
    """Replace the app's HTTP client with a MockTransport handler.

    Returns an installer that swaps in the handler and yields the list
    recording every request the app sends through it.
    """

    def install(handler: HttpHandler) -> list[httpx2.Request]:
        requests: list[httpx2.Request] = []

        def record(request: httpx2.Request) -> httpx2.Response:
            requests.append(request)
            return handler(request)

        async def get_client() -> AsyncGenerator[httpx2.AsyncClient]:
            async with httpx2.AsyncClient(transport=httpx2.MockTransport(record)) as client:
                yield client

        monkeypatch.setitem(app.dependency_overrides, get_http_client, get_client)
        return requests

    return install
