"""Tests for the builtin frontend pages."""

from collections.abc import AsyncGenerator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from httpx2 import ASGITransport, AsyncClient
from pydantic import HttpUrl

from quickticket import frontend
from quickticket.dependencies.auth.provider import get_openid_provider
from quickticket.dependencies.auth.tokens import TokenValidator
from quickticket.oauth import OpenIDProvider
from quickticket.settings import FrontendSettings
from tests.fixtures.auth import AuthController

DISCOVERY = {
    "issuer": "https://idp.example",
    "authorization_endpoint": "https://idp.example/authorize",
    "token_endpoint": "https://idp.example/token",
    "jwks_uri": "https://idp.example/jwks",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
}


def openapi_schema() -> dict[str, object]:
    """Stand in for the schema route the layout links to."""
    return {}


def docs_page() -> HTMLResponse:
    """Stand in for the documentation routes the layout links to."""
    return HTMLResponse("docs")


class StubTokenValidator:
    """Satisfy the dependency without decoding anything.

    Anonymous requests never reach token parsing.
    """

    def parse_access_token(self, raw: str) -> Any:  # noqa: ANN401 - never called
        raise AssertionError("no token should be parsed")

    def parse_id_token(self, raw: str) -> Any:  # noqa: ANN401 - never called
        raise AssertionError("no token should be parsed")


@pytest.fixture
def openid_provider(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> OpenIDProvider:
    provider = OpenIDProvider(
        client_id="test-client",
        client_secret="test-secret",  # noqa: S106
        discovery=DISCOVERY,
    )
    monkeypatch.setitem(app.dependency_overrides, get_openid_provider, lambda: provider)
    return provider


@pytest.fixture
def frontend_settings(app: FastAPI) -> None:
    settings = app.state.settings.model_copy(
        update={
            "frontend": FrontendSettings(
                builtin=True,
                default_redirect_uri="https://test/",
                redirect_uris=[HttpUrl("https://test/*")],
            ),
        },
    )
    app.state.settings = settings


@pytest.fixture
def fake_token_validator(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(app.dependency_overrides, TokenValidator, StubTokenValidator)


@pytest.fixture
async def frontend_client(
    app: FastAPI,
    openid_provider: OpenIDProvider,
    frontend_settings: None,
    fake_token_validator: None,
) -> AsyncGenerator[AsyncClient]:
    app.include_router(frontend.router)
    app.mount("/static", frontend.static, name="static")
    # The layout links to the OpenAPI schema, which the test settings disable.
    app.add_api_route("/openapi.json", openapi_schema, name="openapi")
    app.add_api_route("/docs", docs_page, name="swagger_ui_html")
    app.add_api_route("/redoc", docs_page, name="redoc_html")
    try:
        async with AsyncClient(
            transport=ASGITransport(app),
            base_url="https://test",
        ) as client:
            yield client
    finally:
        app.router.routes = [
            route
            for route in app.router.routes
            if getattr(route, "path", None)
            not in ("/", "/events", "/static", "/openapi.json", "/docs", "/redoc")
        ]


async def test_root_shows_login_page_for_anonymous_user(
    frontend_client: AsyncClient,
    auth: AuthController,
) -> None:
    auth.user = None

    response = await frontend_client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "You are not logged in." in response.text
    assert "https://idp.example/" in response.text
    assert "https://test/" in response.text


async def test_root_shows_profile_for_authenticated_user(
    frontend_client: AsyncClient,
    auth: AuthController,
) -> None:
    assert auth.user is not None

    response = await frontend_client.get("/")

    assert response.status_code == 200
    assert "Test User" in response.text
    assert "test.user@example.com" in response.text


async def test_events_page_renders(frontend_client: AsyncClient) -> None:
    response = await frontend_client.get("/events")

    assert response.status_code == 200
    assert "Hello world!" in response.text
