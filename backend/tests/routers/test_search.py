import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient

from quickticket.dependencies.state import get_settings
from quickticket.settings import SearchSettings


async def test_get_search_config(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = app.dependency_overrides[get_settings]()
    settings = base.model_copy(
        update={
            "search": SearchSettings(
                url="http://search:8108",
                public_url="http://127.0.0.1:8108",
                admin_api_key="admin-key",
                api_key="new-search-key",
            ),
        },
    )
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)

    response = await client.get("/api/search/config")

    assert response.status_code == 200
    assert response.json() == {
        "url": "http://127.0.0.1:8108/",
        "api_key": "new-search-key",
    }
    assert response.headers["Cache-Control"] == "no-store"


async def test_get_search_config_unconfigured(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = app.dependency_overrides[get_settings]()
    settings = base.model_copy(update={"search": None})
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)

    response = await client.get("/api/search/config")

    assert response.status_code == 404
    assert response.json() == {"detail": "Search is not configured"}
