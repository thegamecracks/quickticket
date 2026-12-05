"""Fixtures for configuring search and mocking the Meilisearch SDK's HTTP client."""

from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI

from quickticket.dependencies.state import get_settings
from quickticket.search import SEARCH_KEY_UID
from quickticket.settings import SearchSettings
from tests.fixtures.http import HttpHandler, MockTransport

__all__ = (
    "UseSearch",
    "mock_search_transport",
    "respond_with_key",
    "search_settings",
    "search_transport_factory",
    "use_search",
)

UseSearch = Callable[..., list[httpx2.Request]]
"""Configures the app's search settings and returns the recorded requests."""


def search_transport_factory(
    transport: httpx2.MockTransport,
) -> Callable[..., httpx2.AsyncClient]:
    """Build the SDK's HTTP client around a mock transport.

    The SDK constructs its own ``httpx2.AsyncClient``, so tests replace the
    class it constructs instead of injecting a client.
    """

    def factory(**kwargs: Any) -> httpx2.AsyncClient:
        # These configure the transport the SDK would build, which the mock replaces.
        kwargs.pop("verify", None)
        kwargs.pop("http2", None)
        return httpx2.AsyncClient(transport=transport, **kwargs)

    return factory


@pytest.fixture
def search_settings() -> SearchSettings:
    return SearchSettings(
        url="http://search:7700",
        public_url="http://127.0.0.1:7700",
        master_api_key="SearchMasterAPIKey",
    )


_SEARCH_KEY_RESPONSE = {
    "uid": SEARCH_KEY_UID,
    "key": "search-key",
    "name": "QuickTicket search key",
    "description": "QuickTicket search-only key",
    "actions": ["search"],
    "indexes": ["events", "venues", "organizations"],
    "expiresAt": None,
    "createdAt": "2024-01-01T00:00:00Z",
    "updatedAt": "2024-01-01T00:00:00Z",
}
"""The key Meilisearch derives for the search-only key's UID."""


def respond_with_key(request: httpx2.Request) -> httpx2.Response:
    """Respond with the search-only key, as Meilisearch would."""
    return httpx2.Response(200, json=_SEARCH_KEY_RESPONSE)


@pytest.fixture
def mock_search_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> MockTransport:
    """Route the Meilisearch SDK's HTTP client through a MockTransport handler.

    Returns an installer that swaps in the handler and yields the list
    recording every request the SDK sends through it.
    """

    def install(handler: HttpHandler) -> list[httpx2.Request]:
        requests: list[httpx2.Request] = []

        def record(request: httpx2.Request) -> httpx2.Response:
            requests.append(request)
            return handler(request)

        monkeypatch.setattr(
            "meilisearch_python_sdk._client._async_client.HttpxAsyncClient",
            search_transport_factory(httpx2.MockTransport(record)),
        )
        return requests

    return install


@pytest.fixture
async def use_search(app: FastAPI, mock_search_transport: MockTransport) -> UseSearch:
    """Configure the app's search settings, and optionally its search transport."""
    base = await get_settings(app.state)

    def use(
        search: SearchSettings | None,
        handler: HttpHandler | None = None,
    ) -> list[httpx2.Request]:
        settings = base.model_copy(update={"search": search})
        app.state.settings = settings

        if handler is None:
            return []
        return mock_search_transport(handler)

    return use
