from collections.abc import Callable

import httpx2
from httpx2 import AsyncClient

from quickticket.search import SEARCH_KEY_UID
from quickticket.settings import SearchSettings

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

UseSearch = Callable[..., list[httpx2.Request]]


def respond_with_key(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200, json=SEARCH_KEY_RESPONSE)


async def test_get_search_config(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    requests = use_search(search_settings, respond_with_key)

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
    client: AsyncClient,
    use_search: UseSearch,
) -> None:
    use_search(None)

    response = await client.get("/api/search/config")

    assert response.status_code == 500
    assert response.json() == {"detail": "Search is not configured (.env)"}


async def test_get_search_config_unavailable(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused", request=request)

    use_search(search_settings, handler)

    response = await client.get("/api/search/config")

    assert response.status_code == 503
    assert response.json() == {"detail": "Search is unavailable"}


async def test_get_search_config_missing_key(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"code": "api_key_not_found"})

    use_search(search_settings, handler)

    response = await client.get("/api/search/config")

    assert response.status_code == 503


async def test_get_search_config_caches_key(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    requests = use_search(search_settings, respond_with_key)

    assert (await client.get("/api/search/config")).status_code == 200
    assert (await client.get("/api/search/config")).status_code == 200
    assert len(requests) == 1


async def test_get_search_config_refetches_expired_key(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    requests = use_search(search_settings, respond_with_key, ttl=0.0)

    assert (await client.get("/api/search/config")).status_code == 200
    assert (await client.get("/api/search/config")).status_code == 200
    assert len(requests) == 2
