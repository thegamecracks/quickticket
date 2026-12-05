"""Shared fixtures and helpers for the test suite."""

from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import AsyncExitStack, ExitStack
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from io import BytesIO
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import httpx2
import pytest
import time_machine
from asgi_lifespan import LifespanManager
from asynctasq import AsyncTasQIntegration
from fastapi import FastAPI, UploadFile
from fastapi.datastructures import Headers, State
from fastapi_injectable import cleanup_all_exit_stacks, clear_dependency_cache
from httpx2 import ASGITransport, AsyncClient, Response
from obstore.store import MemoryStore
from PIL import Image
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)
from time_machine import Traveller

from quickticket.app import create_app_from_settings
from quickticket.cache import Cache
from quickticket.dependencies.auth import get_user
from quickticket.dependencies.cache import get_cache
from quickticket.dependencies.db import (
    AsyncEngineFactory,
    AsyncSessionDep,
    engine_factory,
    get_async_sessionmaker,
)
from quickticket.dependencies.images import MIN_FILESIZE
from quickticket.dependencies.state import get_http_client, get_settings
from quickticket.dependencies.store import Store, get_object_store
from quickticket.models import Base, Location, Point, User
from quickticket.search import SEARCH_KEY_UID
from quickticket.settings import (
    CacheSettings,
    DatabaseSettings,
    FrontendSettings,
    LogSettings,
    OpenAPISettings,
    S3Settings,
    SearchSettings,
    SecuritySettings,
    Settings,
)
from tests.dataset import Dataset, create_test_models

MakeTraveller = Callable[[datetime], Traveller]
"""Freeze the clock at the given instant and return the new traveller."""

MakeCache = Callable[[], Awaitable[Cache]]
"""Build the in-memory cache the app uses between fetches."""


def isoformat(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


async def assert_keyset_walk(
    client: AsyncClient,
    url: str,
    *,
    expected_ids: Sequence[UUID | str],
    limit: int,
    params: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Walk every page of a keyset-paginated endpoint, treating next as opaque.

    Returns the collected items in the order the endpoint returned them.
    """
    expected_ids = [str(expected_id) for expected_id in expected_ids]
    total = len(expected_ids)
    query = dict(params or {})
    next_key: str | None = None
    collected: list[dict[str, Any]] = []
    pages = 0

    while True:
        request_params = {**query, "limit": str(limit)}
        if next_key is not None:
            request_params["next"] = next_key

        response = await client.get(url, params=request_params)
        assert response.status_code == 200
        data = response.json()
        pages += 1

        assert set(data) == {"items", "next", "total"}
        # total reflects the filters, not the remaining items in the page set
        assert data["total"] == total
        collected.extend(data["items"])

        if data["next"] is None:
            break

        # A non-final page must be full.
        assert len(data["items"]) == limit
        next_key = data["next"]

    # A full final page yields one extra, empty page.
    assert pages == total // limit + 1

    ids = [item["id"] for item in collected]
    assert len(ids) == len(set(ids))
    assert ids == expected_ids
    return collected


def assert_validation_error(
    response: Response,
    *,
    loc: Sequence[str],
    error_type: str,
    msg_contains: str,
) -> None:
    """Assert a 422 whose detail includes an error for the given location."""
    assert response.status_code == 422
    errors = response.json()["detail"]
    assert any(
        error["loc"] == list(loc) and error["type"] == error_type and msg_contains in error["msg"]
        for error in errors
    ), errors


@pytest.fixture
def state() -> State:
    return State()


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def stack() -> AsyncGenerator[AsyncExitStack]:
    async with AsyncExitStack() as stack:
        yield stack


@pytest.fixture
def make_traveller() -> Iterator[MakeTraveller]:
    """Return a factory that freezes the clock at a given instant.

    The clock does not tick, so advance it by shifting the traveller the test
    already holds rather than freezing again. Every traveller is stopped when
    the test ends, keeping the wall clock out of other tests.

    :param at: The timezone-aware instant to freeze the clock at.
    :returns: A traveller frozen at ``at``, stopped after the test.
    """
    with ExitStack() as stack:

        def make(at: datetime) -> Traveller:
            return stack.enter_context(time_machine.travel(at, tick=False))

        yield make


@pytest.fixture(scope="session")
async def engine(anyio_backend: str) -> AsyncGenerator[AsyncEngine]:
    settings = Settings(
        _env_file=None,
        db=DatabaseSettings(url="sqlite+aiosqlite:///:memory:"),
    )

    factory = AsyncEngineFactory()
    async with AsyncExitStack() as stack:
        engine = await factory(settings=settings, stack=stack, state=State())

        # Generate schema from models instead of running the migration scripts
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        yield engine


@pytest.fixture
async def make_session(engine: AsyncEngine) -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    async with engine.begin() as conn:
        try:
            yield async_sessionmaker(
                conn,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
        finally:
            await conn.rollback()


@dataclass(kw_only=True)
class DatasetLoader:
    dataset: Dataset
    make_session: async_sessionmaker[AsyncSession]

    async def load(self) -> None:
        async with self.make_session.begin() as session:
            self.dataset.add_all(session)


@pytest.fixture
def dataset() -> Dataset:
    return create_test_models()


@pytest.fixture
def dataset_loader(
    dataset: Dataset,
    make_session: async_sessionmaker[AsyncSession],
) -> DatasetLoader:
    return DatasetLoader(dataset=dataset, make_session=make_session)


@dataclass(kw_only=True)
class AuthController:
    """The authenication fake used by the app fixture.

    When enabled (the default), dependencies on OptionalUserDep will return
    :attr:`user` regardless of authentication headers/cookies, so tests don't
    need to pass cookies in.

    """

    enabled: bool = True
    """Whether authentication faking is enabled."""

    user: User | None = None
    """The currently authenticated user. Can be mutated in-place."""

    async def get_user(self, session: AsyncSessionDep) -> User | None:
        if not self.enabled:
            raise NotImplementedError  # TODO: resolve get_user() with FastAPI's DI framework
        if self.user is None:
            return None
        return await session.get(User, self.user.id)


@pytest.fixture
def auth() -> AuthController:
    return AuthController()


@pytest.fixture
def store() -> Store:
    return MemoryStore()


def create_base_app(override: Settings | None = None) -> FastAPI:
    base = Settings(
        _env_file=None,
        cache=CacheSettings(url="sqlite:///:memory:"),
        # The database URL is intentionally broken to raise the exception:
        #
        #     sqlalchemy.exc.ArgumentError: Could not parse SQLAlchemy URL from given URL string
        #
        # Using dependency overrides, there should not be any calls to AsyncEngineFactory()
        # other than our fixture which makes in-memory databases pre-initialized with our schema.
        db=DatabaseSettings(url="sqlite+aiosqlite:/"),
        frontend=FrontendSettings(builtin=False),
        log=LogSettings(debug=False, profiling=False),
        openapi=OpenAPISettings(url=None),
        s3=S3Settings(
            url="memory:///",
            region="us-east-1",
            access_key="test-access-key",
            secret_key="test-secret-key",  # noqa: S106
        ),
        security=SecuritySettings(allowed_hosts=["*"]),
    )

    if override is not None:
        merged = {**base.model_dump(exclude_unset=True), **override.model_dump(exclude_unset=True)}
        settings = Settings.model_validate(merged)
    else:
        settings = base

    return create_app_from_settings(settings)


@pytest.fixture(scope="session")
def _base_app() -> FastAPI:
    # This caches the base ASGI app per test session which drastically improves performance.
    # Tests use the app fixture which supplies per-function fixtures like the engine.
    return create_base_app()


@pytest.fixture(autouse=True)
def asynctasq_dispatcher(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Replace the dispatcher so no test dispatches to a real queue."""
    # https://github.com/adamrefaey/asynctasq/blob/ac6ca93cd2f04b1e03815c01ccf0404a11a6f773/tests/unit/tasks/types/test_function_task.py#L281-L301
    mock_dispatcher = AsyncMock()  # Dispatcher
    mock_dispatcher.dispatch = AsyncMock(return_value="task-id-123")
    monkeypatch.setattr("asynctasq.core.dispatcher.get_dispatcher", lambda *_: mock_dispatcher)
    return mock_dispatcher


@pytest.fixture(autouse=True)
def asynctasq_driver(
    monkeypatch: pytest.MonkeyPatch,
    asynctasq_dispatcher: AsyncMock,
) -> MagicMock:
    """Replace the driver; without it the app lifespan connects a real one."""
    # https://github.com/adamrefaey/asynctasq/blob/ac6ca93cd2f04b1e03815c01ccf0404a11a6f773/tests/unit/integrations/test_fastapi.py#L21-L27
    mock_driver = MagicMock()  # BaseDriver
    mock_driver.connect = AsyncMock()
    mock_driver.disconnect = AsyncMock()
    integration = partial(AsyncTasQIntegration, driver=mock_driver)
    monkeypatch.setattr("quickticket.app.AsyncTasQIntegration", integration)
    monkeypatch.setattr(
        "asynctasq.integrations.fastapi.Dispatcher",
        lambda driver: asynctasq_dispatcher,
    )
    asynctasq_dispatcher.driver = mock_driver
    return mock_driver


@pytest.fixture
async def app(
    monkeypatch: pytest.MonkeyPatch,
    _base_app: FastAPI,
    state: State,
    stack: AsyncExitStack,
    engine: AsyncEngine,
    make_session: async_sessionmaker[AsyncSession],
    auth: AuthController,
    store: Store,
) -> AsyncGenerator[FastAPI]:
    for k in _base_app.state:
        state[k] = _base_app.state[k]
    monkeypatch.setattr(_base_app, "state", state)

    overrides = _base_app.dependency_overrides
    monkeypatch.setitem(overrides, engine_factory, lambda: engine)
    monkeypatch.setitem(overrides, get_async_sessionmaker, lambda: make_session)
    monkeypatch.setitem(overrides, get_object_store, lambda: store)
    monkeypatch.setitem(overrides, get_user, auth.get_user)

    async with make_session.begin() as session:
        auth.user = User(
            display_name="Test User",
            first_name="Test",
            last_name="User",
            email="test.user@example.com",
            locations=[
                Location(
                    display_name="Test Location",
                    formatted_address="123 Test Street, Testville, ON K1A 0A1, Canada",
                    location_coords=Point(lat=45.4215, lng=-75.6972),
                ),
            ],
        )
        session.add(auth.user)

    monkeypatch.setattr("quickticket.app.AsyncExitStack", lambda: stack)
    try:
        async with LifespanManager(_base_app):
            yield _base_app
    finally:
        # Reset dependencies for @injectable functions
        # https://github.com/JasperSui/fastapi-injectable/blob/v1.6.2/src/fastapi_injectable/pytest_plugin.py
        await cleanup_all_exit_stacks()
        await clear_dependency_cache()


# https://fastapi.tiangolo.com/advanced/async-tests/
@pytest.fixture
async def client(app: FastAPI) -> AsyncGenerator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app), base_url="https://test") as client:
        yield client


HttpHandler = Callable[[httpx2.Request], httpx2.Response]
"""A handler for a MockTransport-backed HTTP client."""

MockSearchTransport = Callable[[HttpHandler], list[httpx2.Request]]
"""Replace the app's HTTP client with a MockTransport handler."""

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
def mock_http_client(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> MockSearchTransport:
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


@pytest.fixture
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
"""The key Meilisearch derives for the search-only key's UID."""


def respond_with_key(request: httpx2.Request) -> httpx2.Response:
    """Respond with the search-only key, as Meilisearch would."""
    return httpx2.Response(200, json=SEARCH_KEY_RESPONSE)


@pytest.fixture
def mock_search_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> MockSearchTransport:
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
async def make_cache(stack: AsyncExitStack) -> MakeCache:
    """Return a factory building the in-memory cache the app uses between fetches."""

    async def make() -> Cache:
        return await get_cache(
            state=State(),
            stack=stack,
            settings=Settings(_env_file=None, cache=CacheSettings(url="sqlite:///:memory:")),
        )

    return make


@pytest.fixture
async def use_search(
    app: FastAPI,
    mock_search_transport: MockSearchTransport,
) -> UseSearch:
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


@pytest.fixture(scope="session")
def black_image_bytes() -> bytes:
    # Should be small, ~1000 bytes
    image = Image.new("L", (640, 640))
    with BytesIO() as f:
        image.save(f, "webp", quality=0, method=0)
        data = f.getvalue()

    # Happy-path uploads must clear the minimum filesize, otherwise they fail
    # for the wrong reason in every test that uses this fixture.
    assert len(data) >= MIN_FILESIZE
    return data


@pytest.fixture
def image(black_image_bytes: bytes) -> UploadFile:
    return UploadFile(
        BytesIO(black_image_bytes),
        # Filename is required for uploads. Omitting will fail with
        # `Value error, Expected UploadFile, received: <class 'str'>`.
        filename="image.webp",
        size=len(black_image_bytes),
        headers=Headers({"Content-Type": "image/webp"}),
    )
