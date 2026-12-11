"""Tests for OpenID authentication routes."""

import asyncio
import hashlib
from base64 import urlsafe_b64encode
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack
from contextvars import ContextVar
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import anyio
import pytest
from authlib.integrations.base_client import OAuthError
from fastapi import FastAPI, HTTPException
from fastapi.datastructures import State
from httpx2 import AsyncClient, Response as HTTPResponse
from joserfc.errors import ExpiredTokenError, JoseError
from pydantic import HttpUrl
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import Request

from quickticket.dependencies.auth import OptionalUserDep
from quickticket.dependencies.auth.provider import get_openid_provider
from quickticket.dependencies.auth.redirects import get_post_redirect_uri
from quickticket.dependencies.auth.tokens import AccessToken, IdToken, TokenValidator
from quickticket.dependencies.auth.users import TokenRefresher, get_token_refresher, get_user
from quickticket.dependencies.db import (
    AsyncEngineFactory,
    AsyncSessionDep,
    engine_factory,
    get_async_sessionmaker,
)
from quickticket.dependencies.state import get_settings
from quickticket.models import Base, OpenIDIdentity, User, UserID
from quickticket.oauth import OAuth2Client, OpenIDProvider, TokenExchangeResponse
from quickticket.settings import DatabaseSettings, FrontendSettings, OpenIDSettings, Settings
from tests.fixtures.auth import AuthController

DISCOVERY = {
    "issuer": "https://idp.example",
    "authorization_endpoint": "https://idp.example/authorize",
    "token_endpoint": "https://idp.example/token",
    "jwks_uri": "https://idp.example/jwks",
    "end_session_endpoint": "https://idp.example/logout",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
    "scopes_supported": ["openid", "email", "profile", "offline_access"],
    "grant_types_supported": ["authorization_code"],
    "code_challenge_methods_supported": ["S256"],
}
"""Discovery document for a provider that never needs to be contacted."""


def install_provider(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    discovery: dict[str, Any],
) -> OpenIDProvider:
    provider = OpenIDProvider(
        client_id="test-client",
        client_secret="test-secret",  # noqa: S106
        discovery=discovery,
    )
    monkeypatch.setitem(app.dependency_overrides, get_openid_provider, lambda: provider)
    return provider


@pytest.fixture
def openid_provider(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> OpenIDProvider:
    """Fake only the network boundary, leaving the OAuth2 client real."""
    return install_provider(app, monkeypatch, DISCOVERY)


@pytest.fixture
def openid_provider_without_logout(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> OpenIDProvider:
    """Return a provider that does not support RP-initiated logout."""
    discovery = {key: value for key, value in DISCOVERY.items() if key != "end_session_endpoint"}
    return install_provider(app, monkeypatch, discovery)


def code_challenge(code_verifier: str) -> str:
    """Return the S256 PKCE challenge for a code verifier."""
    digest = hashlib.sha256(code_verifier.encode()).digest()
    return urlsafe_b64encode(digest).rstrip(b"=").decode()


async def test_login_redirects_to_provider(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
) -> None:
    auth.user = None

    response = await client.post("/api/auth/login")
    assert response.status_code == 303

    url = urlparse(response.headers["location"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://idp.example/authorize"
    query = parse_qs(url.query)
    assert query["client_id"] == ["test-client"]
    assert query["redirect_uri"] == ["https://test/api/auth/post-login"]
    assert query["code_challenge_method"] == ["S256"]

    # The cached verifier must be the one the challenge commits to.
    state = query["state"][0]
    verifier = await app.state.cache.get(f"oauth-state-{state}")
    assert verifier is not None
    assert code_challenge(verifier) == query["code_challenge"][0]

    # /post-login compares the state and nonce against these cookies.
    assert set(response.cookies) == {
        "oauth-nonce",
        "oauth-state",
        "oauth-post-redirect",
    }


async def test_login_does_not_skip_provider_for_authenticated_user(
    client: AsyncClient,
    auth: AuthController,
) -> None:
    """An authenticated login must still fail when the provider is unreachable.

    These are the expected facts of the underlying dependencies:
    1. OptionalUserDep cannot return a user unless it has a valid access token
    2. TokenValidator cannot return an access token without the provider's JWKs
    3. OpenIDProviderJWKsDep cannot return JWKs unless fetched from the provider (or cached)
    4. OpenIDProviderDep cannot return unless it responds to discovery URL (or cached)

    It is highly improbable to produce an authenticated user with JWKs while the provider is down
    unless the cached responses were poisoned, in which case we have bigger issues.
    """
    assert auth.user is not None

    response = await client.post("/api/auth/login")
    assert response.status_code == 501
    assert response.json() == {"detail": "OpenID is not configured (.env)"}
    assert set(response.cookies) == set()


@dataclass
class FakeTokenValidator:
    """Return canned tokens for the raw strings the fake provider issues."""

    nonce: str

    def parse_access_token(self, raw: str) -> AccessToken:
        return AccessToken.model_validate(
            {
                "header": {"alg": "RS256", "typ": "JWT", "kid": "test"},
                "claims": {
                    "exp": 4102444800,
                    "iat": 1700000000,
                    "iss": "https://idp.example",
                    "sub": "test-sub",
                    "typ": "Bearer",
                    "azp": "test-client",
                    "scope": "openid email profile",
                },
                "raw": raw,
            },
        )

    def parse_id_token(self, raw: str) -> IdToken:
        return IdToken.model_validate(
            {
                "header": {"alg": "RS256", "typ": "JWT", "kid": "test"},
                "claims": {
                    "exp": 4102444800,
                    "iat": 1700000000,
                    "iss": "https://idp.example",
                    "sub": "test-sub",
                    "typ": "ID",
                    "azp": "test-client",
                    "jti": "test-jti",
                    "sid": "test-sid",
                    "auth_time": 1700000000,
                    "aud": "test-client",
                    "at_hash": "test-at-hash",
                    "acr": "1",
                    "email_verified": True,
                    "name": "Test User",
                    "groups": [],
                    "preferred_username": "testuser",
                    "given_name": "Test",
                    "family_name": "User",
                    "email": "new.user@example.com",
                    "nonce": self.nonce,
                },
                "raw": raw,
            },
        )


class InvalidTokenValidator:
    """Reject every token as malformed."""

    def parse_access_token(self, raw: str) -> AccessToken:
        raise JoseError("malformed token")

    def parse_id_token(self, raw: str) -> IdToken:
        raise JoseError("malformed token")


@dataclass
class CorruptTokenValidator(FakeTokenValidator):
    """Report only the named raw tokens as malformed."""

    corrupt: frozenset[str] = field(default_factory=frozenset)

    def parse_access_token(self, raw: str) -> AccessToken:
        if raw in self.corrupt:
            raise JoseError("corrupt token")
        return super().parse_access_token(raw)


@dataclass
class ExpiredTokenValidator(FakeTokenValidator):
    """Report the raw tokens the fake provider issued as expired."""

    expired: frozenset[str] = field(default_factory=frozenset)

    def parse_access_token(self, raw: str) -> AccessToken:
        if raw in self.expired:
            raise ExpiredTokenError("exp")
        return super().parse_access_token(raw)

    def parse_id_token(self, raw: str) -> IdToken:
        if raw in self.expired:
            raise ExpiredTokenError("exp")
        return super().parse_id_token(raw)


@dataclass
class RotatingTokenValidator(FakeTokenValidator):
    """Report the login's tokens as expired until a refresh rotates them."""

    expired: bool = True
    observations: int = 0
    on_second_observation: asyncio.Event = field(default_factory=asyncio.Event)

    def parse_access_token(self, raw: str) -> AccessToken:
        if self.expired:
            if raw == "access-token":
                self.observations += 1
                if self.observations == 2:
                    self.on_second_observation.set()
            raise ExpiredTokenError("exp")
        return super().parse_access_token(raw)

    def parse_id_token(self, raw: str) -> IdToken:
        if self.expired:
            raise ExpiredTokenError("exp")
        return super().parse_id_token(raw)


class InstrumentedTokenRefresher(TokenRefresher):
    """Signal when a second request asks for the same user's refresh lock."""

    def __init__(self, contended: asyncio.Event) -> None:
        super().__init__()
        self.contended = contended
        self.calls: dict[UserID, int] = {}

    def get_lock(self, user_id: UserID) -> anyio.Lock:
        lock = super().get_lock(user_id)
        self.calls[user_id] = self.calls.get(user_id, 0) + 1
        if self.calls[user_id] == 2:
            self.contended.set()
        return lock


class RotatingProvider:
    """Fake provider that rotates refresh tokens and gates the race."""

    def __init__(self, validator: RotatingTokenValidator, race_detected: asyncio.Event) -> None:
        self.validator = validator
        self.race_detected = race_detected
        self.first_refreshing = asyncio.Event()
        self.allow_failure = asyncio.Event()
        self.request_label: ContextVar[str] = ContextVar("request_label")
        self.calls = 0
        self.refreshed: list[str] = []
        self.owner_label: str | None = None

    async def refresh_token(self, refresh_token: str) -> TokenExchangeResponse:
        self.calls += 1
        self.refreshed.append(refresh_token)
        if self.calls == 1:
            self.owner_label = self.request_label.get()
            self.first_refreshing.set()
            # Hold this refresh until the other request has either read the
            # expired tokens (unfixed) or started waiting on the lock (fixed).
            await asyncio.wait_for(self.race_detected.wait(), timeout=5)
            self.validator.expired = False
            return TokenExchangeResponse(
                access_token="access-token-2",  # noqa: S106
                expires_in=300,
                refresh_expires_in=1800,
                refresh_token="refresh-token-2",  # noqa: S106
                token_type="Bearer",  # noqa: S106
                id_token="id-token-2",  # noqa: S106
                scope="openid email profile",
                expires_at=4102444800,
            )

        # Only an uncoordinated implementation reaches this call. Answer after
        # the first request persists, so the clearing lands last.
        await asyncio.wait_for(self.allow_failure.wait(), timeout=5)
        raise OAuthError(error="invalid_grant")


@pytest.fixture
async def auth_settings(app: FastAPI) -> Settings:
    """Add the OpenID and frontend settings the login flow requires."""
    base = await get_settings(app.state)
    settings = base.model_copy(
        update={
            "openid": OpenIDSettings(
                client_id="test-client",
                client_secret="test-secret",  # noqa: S106
                discovery_url="https://idp.example/.well-known/openid-configuration",
            ),
            "frontend": FrontendSettings(
                builtin=False,
                default_redirect_uri="https://test/",
                redirect_uris=[HttpUrl("https://test/*")],
            ),
        },
    )
    app.state.settings = settings
    return settings


async def start_login(
    client: AsyncClient,
    auth: AuthController,
) -> dict[str, list[str]]:
    """Start the login redirect and return its query parameters."""
    auth.user = None

    login = await client.post("/api/auth/login")
    assert login.status_code == 303
    return parse_qs(urlparse(login.headers["location"]).query)


def install_fake_token_exchange(monkeypatch: pytest.MonkeyPatch) -> None:
    """Answer the provider's token endpoint with the fake provider's tokens."""

    async def fetch_token(*_args: object, **_kwargs: object) -> TokenExchangeResponse:
        return TokenExchangeResponse(
            access_token="access-token",  # noqa: S106
            expires_in=300,
            refresh_expires_in=1800,
            refresh_token="refresh-token",  # noqa: S106
            token_type="Bearer",  # noqa: S106
            id_token="id-token",  # noqa: S106
            scope="openid email profile",
            expires_at=4102444800,
        )

    monkeypatch.setattr(OAuth2Client, "fetch_token", fetch_token)


async def complete_login(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    auth: AuthController,
) -> HTTPResponse:
    """Run the login redirect and the post-login callback, returning the callback."""
    query = await start_login(client, auth)

    validator = FakeTokenValidator(nonce=query["nonce"][0])
    monkeypatch.setitem(app.dependency_overrides, TokenValidator, lambda: validator)
    install_fake_token_exchange(monkeypatch)

    return await client.get("/api/auth/post-login", params={"state": query["state"][0]})


async def complete_login_with_real_auth(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    auth: AuthController,
) -> HTTPResponse:
    """Complete a login and stop faking ``get_user`` for subsequent requests."""
    response = await complete_login(client, app, monkeypatch, auth)
    assert response.status_code == 303
    # Exercise the real session -> user resolution.
    monkeypatch.delitem(app.dependency_overrides, get_user, raising=False)
    return response


def set_cookie_names(response: HTTPResponse) -> dict[str, str]:
    """Map each Set-Cookie header's name to its Max-Age attribute."""
    return {
        name: morsel["max-age"]
        for header in response.headers.get_list("set-cookie")
        for name, morsel in SimpleCookie(header).items()
    }


async def test_login_redirects_authenticated_user(
    client: AsyncClient,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
) -> None:
    assert auth.user is not None

    response = await client.post("/api/auth/login")

    assert response.status_code == 303
    assert response.headers["location"] == "https://test/"


async def test_post_login_registers_user(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = await complete_login(client, app, monkeypatch, auth)

    assert response.status_code == 303
    assert response.headers["location"] == "https://test/"

    cookies = set_cookie_names(response)
    # The flow cookies must not outlive the flow.
    for name in ("oauth-nonce", "oauth-state", "oauth-post-redirect"):
        assert cookies.get(name) == "0", name

    async with make_session.begin() as session:
        user = await session.scalar(select(User).where(User.email == "new.user@example.com"))
        assert user is not None
        assert user.display_name == "testuser"
        assert user.first_name == "Test"
        assert user.last_name == "User"

        identity = await session.scalar(
            select(OpenIDIdentity).where(OpenIDIdentity.user_id == user.id),
        )
        assert identity is not None
        assert identity.issuer == "https://idp.example"
        assert identity.sub == "test-sub"


async def test_post_login_rejects_state_mismatch(
    client: AsyncClient,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    fake_token_validator: None,
) -> None:
    await start_login(client, auth)

    response = await client.get("/api/auth/post-login", params={"state": "wrong"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid or expired state"}


async def test_post_login_rejects_missing_code_verifier(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    fake_token_validator: None,
) -> None:
    query = await start_login(client, auth)
    state = query["state"][0]
    await app.state.cache.delete(f"oauth-state-{state}")

    response = await client.get("/api/auth/post-login", params={"state": state})

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid or expired state"}


async def test_post_login_rejects_invalid_tokens(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    query = await start_login(client, auth)
    monkeypatch.setitem(
        app.dependency_overrides,
        TokenValidator,
        InvalidTokenValidator,
    )
    install_fake_token_exchange(monkeypatch)

    response = await client.get(
        "/api/auth/post-login",
        params={"state": query["state"][0]},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "OpenID returned invalid tokens"}


async def test_post_login_rejects_nonce_mismatch(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    query = await start_login(client, auth)
    monkeypatch.setitem(
        app.dependency_overrides,
        TokenValidator,
        lambda: FakeTokenValidator(nonce="wrong-nonce"),
    )
    install_fake_token_exchange(monkeypatch)

    response = await client.get(
        "/api/auth/post-login",
        params={"state": query["state"][0]},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "OpenID returned invalid tokens"}


async def test_post_login_links_existing_user_by_email(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with make_session.begin() as session:
        existing = User(
            display_name="Existing",
            first_name="Existing",
            last_name="User",
            email="new.user@example.com",
        )
        session.add(existing)
    existing_id = existing.id

    response = await complete_login(client, app, monkeypatch, auth)
    assert response.status_code == 303

    async with make_session.begin() as session:
        user = await session.scalar(select(User).where(User.email == "new.user@example.com"))
        assert user is not None
        assert user.id == existing_id

        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        assert identity.user_id == existing_id


async def test_logout_without_post_logout_keeps_session(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)
    assert (await client.get("/api/profile/@me")).status_code == 200

    response = await client.post("/api/auth/logout")
    assert response.status_code == 303
    assert response.headers["location"].startswith("https://idp.example/logout?")

    response = await client.get("/api/profile/@me")
    assert response.status_code == 200


async def test_logout_without_login_redirects_to_provider(
    client: AsyncClient,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    fake_token_validator: None,
) -> None:
    response = await client.post("/api/auth/logout")

    assert response.status_code == 303
    assert response.headers["location"].startswith("https://idp.example/logout?")


async def test_logout_without_login_or_provider_support_redirects_home(
    client: AsyncClient,
    openid_provider_without_logout: OpenIDProvider,
    auth_settings: Settings,
    fake_token_validator: None,
) -> None:
    response = await client.post("/api/auth/logout")

    assert response.status_code == 307
    assert response.headers["location"] == "https://test/"


async def test_post_logout_ends_session(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)
    assert (await client.get("/api/profile/@me")).status_code == 200

    logout = await client.post("/api/auth/logout")
    state = parse_qs(urlparse(logout.headers["location"]).query)["state"][0]

    response = await client.get("/api/auth/post-logout", params={"state": state})
    assert response.status_code == 307
    assert response.headers["location"] == "https://test/"

    assert (await client.get("/api/profile/@me")).status_code == 401


async def test_post_logout_rejects_state_mismatch(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)
    assert (await client.post("/api/auth/logout")).status_code == 303

    response = await client.get("/api/auth/post-logout", params={"state": "wrong"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid or expired state"}


async def test_logout_without_provider_support_ends_session(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider_without_logout: OpenIDProvider,
    auth_settings: Settings,
    make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)
    assert (await client.get("/api/profile/@me")).status_code == 200

    response = await client.post("/api/auth/logout")
    assert response.status_code == 307
    assert response.headers["location"] == "https://test/"

    assert (await client.get("/api/profile/@me")).status_code == 401

    async with make_session.begin() as session:
        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        assert identity.access_token is None
        assert identity.access_token_expiry is None
        assert identity.refresh_token is None
        assert identity.refresh_token_expiry is None
        assert identity.id_token is None


def expire_stored_tokens(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the tokens the fake provider issued look expired."""
    monkeypatch.setitem(
        app.dependency_overrides,
        TokenValidator,
        lambda: ExpiredTokenValidator(nonce="", expired=frozenset({"access-token", "id-token"})),
    )


@pytest.fixture
async def file_make_session(
    app: FastAPI,
    stack: AsyncExitStack,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> async_sessionmaker[AsyncSession]:
    """Point the app at a file-backed database so requests get their own connections.

    The in-memory fixture shares one connection between every session in a test,
    so two concurrent requests collide on savepoints. A file-backed engine lets
    each request open its own connection, like the production database does.
    """
    settings = Settings(
        _env_file=None,
        db=DatabaseSettings(url=f"sqlite+aiosqlite:///{tmp_path / 'quickticket.db'}"),
    )
    engine = await AsyncEngineFactory()(settings=settings, stack=stack, state=State())
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    make_session = async_sessionmaker(engine, expire_on_commit=False)

    async def sessionmaker() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
        yield make_session

    monkeypatch.setitem(app.dependency_overrides, get_async_sessionmaker, sessionmaker)
    monkeypatch.setitem(app.dependency_overrides, engine_factory, lambda: engine)
    return make_session


@pytest.fixture
def auth_query_route(app: FastAPI) -> Iterator[None]:
    """Add an authenticated route that queries the database after resolving the user.

    This lets a test trigger a token refresh and then execute a query in the
    same request. That reproduces #224, where the refresh's ``commit()`` closed
    the request transaction and the next statement failed with
    ``InvalidRequestError``.
    """

    async def probe_auth_query(
        user: OptionalUserDep,
        session: AsyncSessionDep,
    ) -> dict[str, bool]:
        await session.execute(text("SELECT 1"))
        return {"authenticated": user is not None}

    app.add_api_route("/probe/auth-query", probe_auth_query, methods=["GET"])
    try:
        yield
    finally:
        app.router.routes = [
            route
            for route in app.router.routes
            if getattr(route, "path", None) != "/probe/auth-query"
        ]


async def test_failed_refresh_clears_tokens(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    make_session: async_sessionmaker[AsyncSession],
    auth_query_route: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)

    # The stored tokens are expired and the provider refuses to refresh them.
    expire_stored_tokens(app, monkeypatch)

    refreshed: list[str] = []

    async def refresh_token(self: OAuth2Client, refresh_token: str) -> TokenExchangeResponse:
        refreshed.append(refresh_token)
        raise OAuthError(error="invalid_grant")

    monkeypatch.setattr(OAuth2Client, "refresh_token", refresh_token)

    # The failed refresh commits its token clearing before the route queries.
    response = await client.get("/probe/auth-query")
    assert response.status_code == 200
    assert response.json() == {"authenticated": False}
    assert refreshed == ["refresh-token"]

    # The session must be de-authenticated for subsequent requests.
    assert (await client.get("/api/profile/@me")).status_code == 401

    # The dead tokens must not be retried on every request.
    async with make_session.begin() as session:
        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        assert identity.access_token is None
        assert identity.access_token_expiry is None
        assert identity.refresh_token is None
        assert identity.refresh_token_expiry is None
        assert identity.id_token is None


async def test_corrupt_stored_tokens_are_refreshed(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)

    async with make_session.begin() as session:
        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        identity.access_token = "corrupt-access-token"  # noqa: S105

    validator = CorruptTokenValidator(
        nonce="",
        corrupt=frozenset({"corrupt-access-token"}),
    )
    monkeypatch.setitem(app.dependency_overrides, TokenValidator, lambda: validator)

    refreshed: list[str] = []

    async def refresh_token(self: OAuth2Client, refresh_token: str) -> TokenExchangeResponse:
        refreshed.append(refresh_token)
        return TokenExchangeResponse(
            access_token="access-token-2",  # noqa: S106
            expires_in=300,
            refresh_expires_in=1800,
            refresh_token="refresh-token-2",  # noqa: S106
            token_type="Bearer",  # noqa: S106
            id_token="id-token-2",  # noqa: S106
            scope="openid email profile",
            expires_at=4102444800,
        )

    monkeypatch.setattr(OAuth2Client, "refresh_token", refresh_token)

    response = await client.get("/api/profile/@me")
    assert response.status_code == 200
    assert refreshed == ["refresh-token"]

    async with make_session.begin() as session:
        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        assert identity.access_token == "access-token-2"  # noqa: S105


async def test_missing_refresh_token_clears_stored_tokens(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    make_session: async_sessionmaker[AsyncSession],
    auth_query_route: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)

    async with make_session.begin() as session:
        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        identity.refresh_token = None

    expire_stored_tokens(app, monkeypatch)

    response = await client.get("/probe/auth-query")
    assert response.status_code == 200
    assert response.json() == {"authenticated": False}

    async with make_session.begin() as session:
        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        assert identity.access_token is None
        assert identity.access_token_expiry is None
        assert identity.refresh_token is None
        assert identity.refresh_token_expiry is None
        assert identity.id_token is None


async def test_missing_identity_clears_login(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)

    async with make_session.begin() as session:
        await session.execute(delete(OpenIDIdentity))

    response = await client.get("/api/profile/@me")
    assert response.status_code == 401


async def test_expired_tokens_are_refreshed(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    make_session: async_sessionmaker[AsyncSession],
    auth_query_route: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)

    expire_stored_tokens(app, monkeypatch)

    refreshed: list[str] = []

    async def refresh_token(self: OAuth2Client, refresh_token: str) -> TokenExchangeResponse:
        refreshed.append(refresh_token)
        return TokenExchangeResponse(
            access_token="access-token-2",  # noqa: S106
            expires_in=300,
            refresh_expires_in=1800,
            refresh_token="refresh-token-2",  # noqa: S106
            token_type="Bearer",  # noqa: S106
            id_token="id-token-2",  # noqa: S106
            scope="openid email profile",
            expires_at=4102444800,
        )

    monkeypatch.setattr(OAuth2Client, "refresh_token", refresh_token)

    # The successful refresh commits its rotated tokens before the route queries.
    response = await client.get("/probe/auth-query")
    assert response.status_code == 200
    assert response.json() == {"authenticated": True}
    assert refreshed == ["refresh-token"]

    # The refreshed tokens replace the expired ones and are reused afterwards.
    profile = await client.get("/api/profile/@me")
    assert profile.status_code == 200
    assert profile.json()["display_name"] == "testuser"
    assert refreshed == ["refresh-token"]

    async with make_session.begin() as session:
        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        assert identity.access_token == "access-token-2"  # noqa: S105
        assert identity.refresh_token == "refresh-token-2"  # noqa: S105
        assert identity.id_token == "id-token-2"  # noqa: S105


async def test_concurrent_requests_refresh_once(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    file_make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two concurrent requests must not race to use the same refresh token.

    The fake provider rotates refresh tokens, so the second refresh with the
    original token fails. Without coordination, the failing request clears the
    tokens that the successful request just persisted, logging the user out.
    """
    await complete_login_with_real_auth(client, app, monkeypatch, auth)

    race_detected = asyncio.Event()
    validator = RotatingTokenValidator(nonce="", on_second_observation=race_detected)
    monkeypatch.setitem(app.dependency_overrides, TokenValidator, lambda: validator)

    refresher = InstrumentedTokenRefresher(race_detected)
    monkeypatch.setitem(app.dependency_overrides, get_token_refresher, lambda: refresher)

    provider = RotatingProvider(validator, race_detected)
    # The bound method ignores the OAuth2Client instance it is patched onto.
    monkeypatch.setattr(OAuth2Client, "refresh_token", provider.refresh_token)

    async def get_profile(label: str) -> HTTPResponse:
        provider.request_label.set(label)
        return await client.get("/api/profile/@me")

    first = asyncio.create_task(get_profile("first"))
    second = asyncio.create_task(get_profile("second"))
    try:
        await asyncio.wait_for(provider.first_refreshing.wait(), timeout=5)
        await asyncio.wait_for(race_detected.wait(), timeout=5)
        assert provider.owner_label is not None
        owner = {"first": first, "second": second}[provider.owner_label]
        await owner
        provider.allow_failure.set()
        responses = [await first, await second]
    finally:
        provider.allow_failure.set()
        for task in (first, second):
            task.cancel()
        await asyncio.gather(first, second, return_exceptions=True)

    assert provider.refreshed == ["refresh-token"]
    assert [response.status_code for response in responses] == [200, 200]
    assert [response.json()["email"] for response in responses] == ["new.user@example.com"] * 2

    async with file_make_session.begin() as session:
        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        assert identity.access_token == "access-token-2"  # noqa: S105
        assert identity.refresh_token == "refresh-token-2"  # noqa: S105
        assert identity.id_token == "id-token-2"  # noqa: S105

    assert (await client.get("/api/profile/@me")).status_code == 200


async def test_post_logout_clears_stored_tokens(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)

    logout = await client.post("/api/auth/logout")
    assert logout.status_code == 303
    state = parse_qs(urlparse(logout.headers["location"]).query)["state"][0]

    response = await client.get("/api/auth/post-logout", params={"state": state})
    assert response.status_code == 307

    # Logging out must not leave a usable refresh token behind.
    async with make_session.begin() as session:
        identity = await session.scalar(select(OpenIDIdentity))
        assert identity is not None
        assert identity.access_token is None
        assert identity.access_token_expiry is None
        assert identity.refresh_token is None
        assert identity.refresh_token_expiry is None
        assert identity.id_token is None


async def test_profile_returns_registered_user(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    login = await complete_login(client, app, monkeypatch, auth)
    assert login.status_code == 303

    # Exercise the real access token -> user resolution.
    monkeypatch.delitem(app.dependency_overrides, get_user, raising=False)

    response = await client.get("/api/profile/@me")
    assert response.status_code == 200
    data = response.json()
    assert data["display_name"] == "testuser"
    assert data["first_name"] == "Test"
    assert data["last_name"] == "User"
    assert data["email"] == "new.user@example.com"

    client.cookies.clear()
    response = await client.get("/api/profile/@me")
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


@pytest.fixture
def fake_token_validator(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    """Answer token validation without fetching the provider's JWKs."""
    monkeypatch.setitem(
        app.dependency_overrides,
        TokenValidator,
        lambda: FakeTokenValidator(nonce=""),
    )


@pytest.fixture
def builtin_auth_settings(
    app: FastAPI,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> Settings:
    """Enable the builtin frontend, which is what exposes the deprecated route."""
    settings = auth_settings.model_copy(
        update={"frontend": auth_settings.frontend.model_copy(update={"builtin": True})},
    )
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    return settings


async def test_validate_returns_access_token(
    client: AsyncClient,
    app: FastAPI,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    builtin_auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await complete_login_with_real_auth(client, app, monkeypatch, auth)

    response = await client.get("/api/auth/validate")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    data = response.json()
    assert set(data) == {"access_token"}
    assert data["access_token"]["raw"] == "access-token"
    assert data["access_token"]["claims"]["sub"] == "test-sub"


async def test_validate_requires_authentication(
    client: AsyncClient,
    openid_provider: OpenIDProvider,
    builtin_auth_settings: Settings,
    fake_token_validator: None,
) -> None:
    response = await client.get("/api/auth/validate")
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


async def test_validate_not_found_without_builtin_frontend(
    client: AsyncClient,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
    fake_token_validator: None,
) -> None:
    response = await client.get("/api/auth/validate")
    assert response.status_code == 404


async def test_login_rejects_disallowed_redirect_uri(
    client: AsyncClient,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
) -> None:
    auth.user = None

    response = await client.post(
        "/api/auth/login",
        params={"redirect_uri": "https://evil.example/"},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid redirect_uri= query parameter"}


async def test_login_accepts_allowed_redirect_uri(
    client: AsyncClient,
    auth: AuthController,
    openid_provider: OpenIDProvider,
    auth_settings: Settings,
) -> None:
    auth.user = None

    response = await client.post(
        "/api/auth/login",
        params={"redirect_uri": "https://test/events"},
    )

    assert response.status_code == 303
    assert response.headers["location"].startswith("https://idp.example/authorize?")


def make_request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [],
            "scheme": "https",
            "server": ("test", 443),
        },
    )


async def test_post_redirect_rejects_disallowed_cookie() -> None:
    settings = Settings(
        _env_file=None,
        frontend=FrontendSettings(
            default_redirect_uri="https://test/",
            redirect_uris=[HttpUrl("https://test/*")],
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        await get_post_redirect_uri(
            settings=settings,
            request=make_request(),
            redirect_cookie=HttpUrl("https://evil.example/"),
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "Invalid oauth-post-redirect cookie"


async def test_post_redirect_accepts_allowed_cookie() -> None:
    settings = Settings(
        _env_file=None,
        frontend=FrontendSettings(
            default_redirect_uri="https://test/",
            redirect_uris=[HttpUrl("https://test/*")],
        ),
    )

    url = await get_post_redirect_uri(
        settings=settings,
        request=make_request(),
        redirect_cookie=HttpUrl("https://test/events"),
    )

    assert str(url) == "https://test/events"


async def test_post_redirect_uses_default_without_cookie() -> None:
    settings = Settings(
        _env_file=None,
        frontend=FrontendSettings(
            default_redirect_uri="https://test/",
            redirect_uris=[HttpUrl("https://test/*")],
        ),
    )

    url = await get_post_redirect_uri(
        settings=settings,
        request=make_request(),
        redirect_cookie=None,
    )

    assert str(url) == "https://test/"
