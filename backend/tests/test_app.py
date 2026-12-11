"""Tests for application middleware and exception handling."""

import logging
import sys
from collections.abc import AsyncGenerator
from http.cookies import SimpleCookie
from pathlib import Path
from typing import NoReturn

import pytest
from asgi_lifespan import LifespanManager
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request, Response
from fastapi.responses import RedirectResponse
from httpx2 import ASGITransport, AsyncClient, Response as HTTPResponse
from pydantic import Secret

from quickticket.app import (
    add_profiling_middleware,
    app as create_production_app,
    create_app_for_dependency_injection,
    preserve_headers,
)
from quickticket.dependencies.auth import get_user
from quickticket.dependencies.db import AsyncEngineFactory, engine_factory
from quickticket.errors import EntityNotFound, ForcedResponse, ORMEntityNotFound
from quickticket.models import Venue
from quickticket.settings import (
    FrontendSettings,
    LogSettings,
    OpenAPISettings,
    SecuritySettings,
    Settings,
)
from tests.fixtures.app import create_base_app


@pytest.fixture(scope="session")
def probe_app() -> FastAPI:
    """Create the real app with probe routes for exercising ``preserve_headers``."""
    settings = Settings(
        _env_file=None,
        frontend=FrontendSettings(builtin=False),
        log=LogSettings(debug=False, profiling=False),
        openapi=OpenAPISettings(url=None),
    )
    app = create_base_app(settings)
    # The app-wide rate limit dependency identifies anonymous clients by address,
    # but resolving a user would require OpenID settings these probes don't need.
    app.dependency_overrides[get_user] = lambda: None

    @app.post("/probe/cookies", response_model=None)
    async def cookies(response: Response) -> NoReturn:
        """Simulate a redirect after setting multiple cookies (login/logout)."""
        response.set_cookie("oauth-nonce", "nonce", max_age=1800, path="/api/auth")
        response.set_cookie("oauth-state", "state", max_age=1800, path="/api/auth")
        response.set_cookie("oauth-access-token", "access", max_age=300)
        raise ForcedResponse(RedirectResponse("/elsewhere", 303))

    @app.post("/probe/created", status_code=201)
    async def created(response: Response) -> dict[str, int]:
        """Simulate a create route returning plain data with a Location header."""
        response.headers["Location"] = "/probe/created/1"
        return {"id": 1}

    @app.post("/probe/plain-cookie")
    async def plain_cookie(response: Response) -> dict[str, int]:
        """Simulate refreshing a token before returning plain data."""
        response.set_cookie("oauth-access-token", "access", max_age=300)
        return {"id": 2}

    @app.post("/probe/returned-response")
    async def returned_response(response: Response) -> Response:
        """Simulate returning a response object that shares a header with ours."""
        response.headers["X-Shared"] = "same"
        response.headers["X-Temp-Only"] = "temp"
        return Response(headers={"X-Shared": "same"})

    @app.get("/probe/same-response")
    async def same_response(response: Response) -> Response:
        """Simulate a route that returns FastAPI's temporary response object."""
        response.status_code = 200
        response.headers["X-Temp-Only"] = "temp"
        return response

    @app.get("/probe/entity-not-found", response_model=None)
    async def entity_not_found() -> NoReturn:
        raise EntityNotFound("entity is invalid")

    @app.get("/probe/orm-missing-ident", response_model=None)
    async def orm_missing_ident() -> NoReturn:
        raise ORMEntityNotFound(Venue, ())

    @app.get("/probe/orm-not-found/{slug}", response_model=None)
    async def orm_not_found(slug: str) -> NoReturn:
        raise ORMEntityNotFound(Venue, slug)

    return app


@pytest.fixture
async def middleware_client(probe_app: FastAPI) -> AsyncGenerator[AsyncClient]:
    async with (
        LifespanManager(probe_app),
        AsyncClient(
            transport=ASGITransport(probe_app),
            base_url="http://localhost",
        ) as client,
    ):
        yield client


@pytest.fixture(scope="session")
def csrf_app() -> FastAPI:
    """Create the real app with CSRF and cookie encryption enabled."""
    settings = Settings(
        _env_file=None,
        frontend=FrontendSettings(builtin=False),
        log=LogSettings(debug=False, profiling=False),
        openapi=OpenAPISettings(url=None),
        security=SecuritySettings(allowed_hosts=["*"], csrf_secret="test-csrf-secret"),  # noqa: S106
    )
    app = create_base_app(settings)
    app.dependency_overrides[get_user] = lambda: None

    @app.get("/probe/csrf")
    async def read_csrf() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/probe/csrf")
    async def submit_csrf() -> dict[str, bool]:
        return {"ok": True}

    return app


@pytest.fixture
async def csrf_client(csrf_app: FastAPI) -> AsyncGenerator[AsyncClient]:
    async with (
        LifespanManager(csrf_app),
        AsyncClient(
            transport=ASGITransport(csrf_app),
            base_url="https://test",
        ) as client,
    ):
        yield client


def cookie_attributes(response: HTTPResponse) -> list[tuple[str, str, str, bool, bool]]:
    """Return (name, max-age, path, httponly, secure) for each Set-Cookie header."""
    return [
        (
            name,
            morsel["max-age"],
            morsel["path"],
            bool(morsel["httponly"]),
            bool(morsel["secure"]),
        )
        for header in response.headers.get_list("set-cookie")
        for name, morsel in SimpleCookie(header).items()
    ]


def cookie_value(response: HTTPResponse, name: str) -> str | None:
    """Return the value of the named Set-Cookie header, as the client sees it."""
    for header in response.headers.get_list("set-cookie"):
        cookies = SimpleCookie(header)
        if name in cookies:
            return cookies[name].value
    return None


# Regression test for b7a99d4, which de-duplicated headers with
# `response.headers[k] = v` and thereby dropped all but one Set-Cookie header.
async def test_preserve_headers_keeps_multiple_set_cookie_headers(
    middleware_client: AsyncClient,
) -> None:
    response = await middleware_client.post("/probe/cookies")

    assert response.status_code == 303
    assert response.headers["location"] == "/elsewhere"
    # Cookie values are encrypted by the outermost middleware, so only their
    # attributes are observable here.
    assert cookie_attributes(response) == [
        ("oauth-nonce", "1800", "/api/auth", True, True),
        ("oauth-state", "1800", "/api/auth", True, True),
        ("oauth-access-token", "300", "/", True, True),
    ]


async def test_preserve_headers_does_not_duplicate_transferred_headers(
    middleware_client: AsyncClient,
) -> None:
    response = await middleware_client.post("/probe/created")

    assert response.status_code == 201
    assert response.headers.get_list("location") == ["/probe/created/1"]


async def test_preserve_headers_does_not_duplicate_transferred_cookies(
    middleware_client: AsyncClient,
) -> None:
    response = await middleware_client.post("/probe/plain-cookie")

    assert cookie_attributes(response) == [
        ("oauth-access-token", "300", "/", True, True),
    ]


async def test_preserve_headers_transfers_missing_headers_to_returned_response(
    middleware_client: AsyncClient,
) -> None:
    response = await middleware_client.post("/probe/returned-response")

    assert response.headers.get_list("x-shared") == ["same"]
    assert response.headers.get_list("x-temp-only") == ["temp"]


# Regression test: the csrftoken cookie is echoed through x-csrftoken, so the
# exact value the client received must be accepted without re-encoding.
async def test_unsafe_request_with_csrf_cookie_token_succeeds(
    csrf_client: AsyncClient,
) -> None:
    response = await csrf_client.get("/probe/csrf")
    assert response.status_code == 200
    csrf_token = cookie_value(response, "csrftoken")
    assert csrf_token is not None

    response = await csrf_client.post(
        "/probe/csrf",
        headers={"x-csrftoken": csrf_token},
    )

    assert response.status_code == 200


async def test_unsafe_request_without_csrf_header_is_rejected(
    csrf_client: AsyncClient,
) -> None:
    response = await csrf_client.get("/probe/csrf")
    assert response.status_code == 200

    response = await csrf_client.post("/probe/csrf")

    assert response.status_code == 403


async def test_unsafe_request_with_wrong_csrf_token_is_rejected(
    csrf_client: AsyncClient,
) -> None:
    response = await csrf_client.get("/probe/csrf")
    assert response.status_code == 200

    response = await csrf_client.post(
        "/probe/csrf",
        headers={"x-csrftoken": "wrong-token"},
    )

    assert response.status_code == 403


async def test_preserve_headers_returns_temporary_response_unchanged(
    middleware_client: AsyncClient,
) -> None:
    response = await middleware_client.get("/probe/same-response")

    assert response.status_code == 200
    assert response.headers.get_list("x-temp-only") == ["temp"]


async def test_entity_not_found_returns_400(
    middleware_client: AsyncClient,
) -> None:
    response = await middleware_client.get("/probe/entity-not-found")

    assert response.status_code == 400
    assert response.json() == {"detail": "entity is invalid"}


async def test_orm_entity_not_found_without_ident_returns_400(
    middleware_client: AsyncClient,
) -> None:
    response = await middleware_client.get("/probe/orm-missing-ident")

    assert response.status_code == 400
    assert response.json() == {"detail": "Venue not found: ()"}


async def test_orm_entity_not_found_with_non_uuid_path_param_returns_404(
    middleware_client: AsyncClient,
) -> None:
    response = await middleware_client.get("/probe/orm-not-found/my-slug")

    assert response.status_code == 404
    assert response.json() == {"detail": "Venue not found: my-slug"}


@pytest.fixture(scope="session")
def profiling_app() -> FastAPI:
    settings = Settings(
        _env_file=None,
        frontend=FrontendSettings(builtin=False),
        log=LogSettings(debug=False, profiling=True),
        openapi=OpenAPISettings(url=None),
    )
    app = create_base_app(settings)
    app.dependency_overrides[get_user] = lambda: None
    return app


@pytest.fixture
async def profiling_client(profiling_app: FastAPI) -> AsyncGenerator[AsyncClient]:
    async with (
        LifespanManager(profiling_app),
        AsyncClient(
            transport=ASGITransport(profiling_app),
            base_url="http://localhost",
        ) as client,
    ):
        yield client


async def test_profile_query_returns_profiler_html(
    profiling_client: AsyncClient,
) -> None:
    response = await profiling_client.get("/probe/missing?profile=1")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "pyinstrument" in response.text.lower()


async def test_request_without_profile_query_is_not_profiled(
    profiling_client: AsyncClient,
) -> None:
    response = await profiling_client.get("/probe/missing")

    assert response.status_code == 404


def test_add_profiling_middleware_without_pyinstrument(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "pyinstrument", None)
    application = create_base_app()
    middleware_count = len(application.user_middleware)

    add_profiling_middleware(application)

    assert len(application.user_middleware) == middleware_count


def test_app_factory_builds_the_application(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    root = logging.getLogger()
    level = root.level
    handlers = root.handlers[:]
    try:
        application = create_production_app()
    finally:
        root.setLevel(level)
        root.handlers[:] = handlers

    assert application.title == "QuickTicket"
    assert application.openapi_url == "/api/openapi.json"


async def test_create_app_for_dependency_injection_installs_engine_args() -> None:
    settings = Settings(
        _env_file=None,
        frontend=FrontendSettings(builtin=False),
        log=LogSettings(debug=False, profiling=False),
        openapi=OpenAPISettings(url=None),
        security=SecuritySettings(allowed_hosts=["*"]),
    )

    async with create_app_for_dependency_injection(
        settings,
        engine_args={"pool_size": 1},
    ) as application:
        factory = application.dependency_overrides[engine_factory]
        assert isinstance(factory, AsyncEngineFactory)
        assert factory.engine_args == {"pool_size": 1}


def test_create_app_with_secure_secrets_skips_insecure_warnings(
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = Settings(
        _env_file=None,
        frontend=FrontendSettings(builtin=False),
        log=LogSettings(debug=False, profiling=False),
        openapi=OpenAPISettings(url=None),
        security=SecuritySettings(
            allowed_hosts=["*"],
            session_secret="a-secure-session-secret",  # noqa: S106
            cookie_encryption_secrets=[Secret(Fernet.generate_key().decode())],
            csrf_secret="insecure-test-csrf-secret",  # noqa: S106
        ),
    )

    with caplog.at_level(logging.WARNING, logger="quickticket.app"):
        create_base_app(settings)

    messages = [record.message for record in caplog.records]
    assert "session_secret not set, using insecure hardcoded value" not in messages
    assert "cookie_encryption_secrets not set, using insecure hardcoded value" not in messages
    assert "csrf_secret not set, using insecure hardcoded value" in messages


async def test_preserve_headers_returns_response_object_unchanged() -> None:
    request = Request(
        {"type": "http", "method": "GET", "path": "/", "headers": []},
    )
    response = Response()
    request.state.temp_response = response

    async def call_next(_: Request) -> Response:
        return response

    assert await preserve_headers(request, call_next) is response


async def test_create_app_for_dependency_injection_without_engine_args() -> None:
    settings = Settings(
        _env_file=None,
        frontend=FrontendSettings(builtin=False),
        log=LogSettings(debug=False, profiling=False),
        openapi=OpenAPISettings(url=None),
        security=SecuritySettings(allowed_hosts=["*"]),
    )

    async with create_app_for_dependency_injection(settings) as application:
        assert engine_factory not in application.dependency_overrides
