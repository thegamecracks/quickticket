"""Tests for the search configuration route.

The route hands clients the public Meilisearch URL and the cached search-only
key, so these tests cover the response, its cache headers, and how key fetch
failures surface.

"""

from httpx2 import AsyncClient

from quickticket.search import SEARCH_KEY_UID
from quickticket.search.backends import SearchUnavailable
from quickticket.settings import SearchSettings
from tests.fixtures.search import UseSearch
from tests.search.fakes import FakeSearchBackend, a_key


async def test_get_search_config(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    fake = use_search(search_settings, FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()}))

    response = await client.get("/api/search/config")

    assert response.status_code == 200
    assert response.json() == {
        "url": "http://127.0.0.1:7700",
        "api_key": "search-key",
    }
    assert response.headers["Cache-Control"] == "no-store"
    assert fake.calls == [("get_key", SEARCH_KEY_UID)]


async def test_get_search_config_unconfigured(
    client: AsyncClient,
    use_search: UseSearch,
) -> None:
    use_search(None)

    response = await client.get("/api/search/config")

    assert response.status_code == 501
    assert response.json() == {"detail": "Search is not configured (.env)"}


async def test_get_search_config_unavailable(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    fake = use_search(search_settings)
    fake.fail_next("get_key", SearchUnavailable("Connection refused"))

    response = await client.get("/api/search/config")

    assert response.status_code == 503
    assert response.json() == {"detail": "Search is unavailable"}


async def test_get_search_config_missing_key(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    use_search(search_settings)

    response = await client.get("/api/search/config")

    assert response.status_code == 503
    assert response.json() == {"detail": "Search is unavailable"}


async def test_get_search_config_caches_failure(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    fake = use_search(search_settings)

    assert (await client.get("/api/search/config")).status_code == 503
    response = await client.get("/api/search/config")

    assert response.status_code == 503
    assert response.json() == {"detail": "Search is unavailable"}
    assert len(fake.calls) == 1


async def test_get_search_config_caches_key(
    client: AsyncClient,
    search_settings: SearchSettings,
    use_search: UseSearch,
) -> None:
    fake = use_search(search_settings, FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()}))

    assert (await client.get("/api/search/config")).status_code == 200
    assert (await client.get("/api/search/config")).status_code == 200
    assert len(fake.calls) == 1
