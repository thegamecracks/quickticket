from collections.abc import AsyncGenerator, Callable

import httpx2
import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient

from quickticket.dependencies.search import get_search_key_ttl
from quickticket.dependencies.state import get_http_client, get_settings
from quickticket.search import SEARCH_KEY_UID
from quickticket.settings import SearchSettings

Handler = Callable[[httpx2.Request], httpx2.Response]


def use_search(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    search: SearchSettings | None,
    handler: Handler | None = None,
    *,
    ttl: float | None = None,
) -> None:
    base = app.dependency_overrides[get_settings]()
    settings = base.model_copy(update={"search": search})
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)

    if ttl is not None:

        async def get_ttl() -> float:
            return ttl

        monkeypatch.setitem(app.dependency_overrides, get_search_key_ttl, get_ttl)

    if handler is None:
        return

    async def get_client() -> AsyncGenerator[httpx2.AsyncClient]:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler),
        ) as client:
            yield client

    monkeypatch.setitem(app.dependency_overrides, get_http_client, get_client)


def search_settings() -> SearchSettings:
    return SearchSettings(
        url="http://search:7700",
        public_url="http://127.0.0.1:7700",
        master_api_key="SearchMasterAPIKey",
    )


SEARCH_KEY_RESPONSE = {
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


async def test_get_search_config(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json=SEARCH_KEY_RESPONSE)

    use_search(app, monkeypatch, search_settings(), handler)

    response = await client.get("/api/search/config")

    assert response.status_code == 200
    assert response.json() == {
        "url": "http://127.0.0.1:7700",
        "api_key": "search-key",
    }
    assert response.headers["Cache-Control"] == "no-store"
    assert len(requests) == 1
    assert str(requests[0].url) == f"http://search:7700/keys/{SEARCH_KEY_UID}"
    assert requests[0].headers["Authorization"] == "Bearer SearchMasterAPIKey"


async def test_get_search_config_unconfigured(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_search(app, monkeypatch, None)

    response = await client.get("/api/search/config")

    assert response.status_code == 500
    assert response.json() == {"detail": "Search is not configured (.env)"}


async def test_get_search_config_unavailable(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused", request=request)

    use_search(app, monkeypatch, search_settings(), handler)

    response = await client.get("/api/search/config")

    assert response.status_code == 503
    assert response.json() == {"detail": "Search is unavailable"}


async def test_get_search_config_missing_key(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"code": "api_key_not_found"})

    use_search(app, monkeypatch, search_settings(), handler)

    response = await client.get("/api/search/config")

    assert response.status_code == 503


async def test_get_search_config_caches_key(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json=SEARCH_KEY_RESPONSE)

    use_search(app, monkeypatch, search_settings(), handler)

    assert (await client.get("/api/search/config")).status_code == 200
    assert (await client.get("/api/search/config")).status_code == 200
    assert len(requests) == 1


async def test_get_search_config_refetches_expired_key(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json=SEARCH_KEY_RESPONSE)

    use_search(app, monkeypatch, search_settings(), handler, ttl=0.0)

    assert (await client.get("/api/search/config")).status_code == 200
    assert (await client.get("/api/search/config")).status_code == 200
    assert len(requests) == 2
