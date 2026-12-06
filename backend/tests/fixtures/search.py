"""Fixtures for configuring search and replacing its backend with a fake."""

from collections.abc import Callable

import httpx2
import pytest
from fastapi import FastAPI

from quickticket.dependencies.state import get_settings
from quickticket.settings import SearchSettings
from tests.search.fakes import FakeSearchBackend

__all__ = (
    "UseSearch",
    "mock_search_backend",
    "search_settings",
    "search_transport_factory",
    "use_search",
)

UseSearch = Callable[..., FakeSearchBackend]
"""Configures the app's search settings and returns the installed fake backend."""


def search_transport_factory(
    transport: httpx2.MockTransport,
) -> Callable[..., httpx2.AsyncClient]:
    """Build the SDK's HTTP client around a mock transport.

    The SDK constructs its own ``httpx2.AsyncClient``, so its adapter's tests
    replace the class it constructs instead of injecting a client.
    """

    def factory(**kwargs) -> httpx2.AsyncClient:  # noqa: ANN003 - called by meilisearch_python_sdk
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


@pytest.fixture
def mock_search_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[FakeSearchBackend], FakeSearchBackend]:
    """Replace the SDK adapter with a fake, returning the installed fake.

    The app builds its backend inside ``SearchClient.open``, so tests swap the
    adapter it constructs instead of injecting one.
    """

    def install(fake: FakeSearchBackend) -> FakeSearchBackend:
        monkeypatch.setattr(
            "quickticket.search.client.MeilisearchBackend",
            lambda settings: fake,
        )
        return fake

    return install


@pytest.fixture
async def use_search(
    app: FastAPI,
    mock_search_backend: Callable[[FakeSearchBackend], FakeSearchBackend],
) -> UseSearch:
    """Configure the app's search settings, and optionally its backend."""
    base = await get_settings(app.state)

    def use(
        search: SearchSettings | None,
        fake: FakeSearchBackend | None = None,
    ) -> FakeSearchBackend:
        settings = base.model_copy(update={"search": search})
        app.state.settings = settings
        return mock_search_backend(fake if fake is not None else FakeSearchBackend())

    return use
