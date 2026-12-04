"""Tests for the search provisioning commands.

The commands create the search-only key and indexes in a running Meilisearch
instance. These tests invoke them through the CLI and patch the SDK's HTTP
client, covering argument handling, settings validation, and error reporting
without a server.

"""

import asyncio
import json
from pathlib import Path
from typing import Any, ClassVar

import httpx2
import pytest
from click.testing import CliRunner
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from quickticket.cli import main
from quickticket.models import Base
from quickticket.search import (
    CLIENT_TIMEOUT,
    EVENTS_INDEX_UID,
    SearchClient,
    SearchError,
    SearchIndexError,
    SearchKeyError,
)
from tests.conftest import MockSearchTransport
from tests.dataset import Dataset, create_test_models
from tests.search.test_client import index_response, task_response
from tests.tasks.test_search import expected_document

CLIENT_KWARGS = {"base_url": "http://search:7700/", "timeout": CLIENT_TIMEOUT}
"""The keyword arguments every provisioning command builds its HTTP client with."""

SUBCOMMANDS = pytest.mark.parametrize("subcommand", ["init-key", "init-indexes", "reindex"])

PROVISIONERS = pytest.mark.parametrize(
    ("subcommand", "provision"),
    [
        pytest.param("init-key", "provision_key", id="init-key"),
        pytest.param("init-indexes", "provision_indexes", id="init-indexes"),
    ],
)


class FakeClient:
    """Stand in for httpx2.AsyncClient so the CLI test can inspect its kwargs."""

    instances: ClassVar[list[FakeClient]] = []

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        FakeClient.instances.append(self)

    async def aclose(self) -> None:
        pass


@pytest.fixture
def search_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND__SEARCH__URL", "http://search:7700")
    monkeypatch.setenv("BACKEND__SEARCH__PUBLIC_URL", "http://127.0.0.1:7700")
    monkeypatch.setenv("BACKEND__SEARCH__MASTER_API_KEY", "SearchMasterAPIKey")
    FakeClient.instances.clear()


@SUBCOMMANDS
def test_search_init_requires_search_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    subcommand: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in (
        "BACKEND__SEARCH__URL",
        "BACKEND__SEARCH__PUBLIC_URL",
        "BACKEND__SEARCH__MASTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    result = CliRunner().invoke(main, ["search", subcommand])

    assert result.exit_code == 1
    assert "Search is not configured" in result.output


@SUBCOMMANDS
def test_search_init_reports_invalid_search_settings(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    subcommand: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BACKEND__SEARCH__MASTER_API_KEY", "short")

    result = CliRunner().invoke(main, ["search", subcommand])

    assert result.exit_code == 1
    assert "master_api_key" in result.output


@PROVISIONERS
def test_search_init_provisions(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    subcommand: str,
    provision: str,
) -> None:
    calls: list[str] = []

    async def fake_provision(self: SearchClient) -> None:
        calls.append(str(self.settings.url))

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "meilisearch_python_sdk._client._async_client.HttpxAsyncClient",
        FakeClient,
    )
    monkeypatch.setattr(SearchClient, provision, fake_provision)

    result = CliRunner().invoke(main, ["search", subcommand])

    assert result.exit_code == 0
    (client,) = FakeClient.instances
    assert {key: client.kwargs[key] for key in CLIENT_KWARGS} == CLIENT_KWARGS
    assert calls == ["http://search:7700/"]


@pytest.mark.parametrize(
    ("subcommand", "provision", "error"),
    [
        pytest.param("init-key", "provision_key", SearchKeyError, id="init-key"),
        pytest.param(
            "init-indexes",
            "provision_indexes",
            SearchIndexError,
            id="init-indexes",
        ),
    ],
)
def test_search_init_reports_provisioning_failure(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    subcommand: str,
    provision: str,
    error: type[SearchError],
) -> None:
    async def fake_provision(self: SearchClient) -> None:
        raise error("Meilisearch is unreachable")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "meilisearch_python_sdk._client._async_client.HttpxAsyncClient",
        FakeClient,
    )
    monkeypatch.setattr(SearchClient, provision, fake_provision)

    result = CliRunner().invoke(main, ["search", subcommand])

    assert result.exit_code == 1
    assert "Meilisearch is unreachable" in result.output


def seed_database(url: str, dataset: Dataset) -> None:
    """Create the schema and seed a file-backed database for the CLI to read."""

    async def seed() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            async with async_sessionmaker(engine, expire_on_commit=False).begin() as session:
                dataset.add_all(session)
        finally:
            await engine.dispose()

    asyncio.run(seed())


def reindex_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """Point the CLI at a temporary database and return its URL."""
    monkeypatch.chdir(tmp_path)
    url = f"sqlite+aiosqlite:///{tmp_path / 'quickticket.db'}"
    monkeypatch.setenv("BACKEND__DB__URL", url)
    return url


def test_search_reindex_indexes_every_event(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mock_search_transport: MockSearchTransport,
) -> None:
    dataset = create_test_models()
    seed_database(reindex_env(monkeypatch, tmp_path), dataset)
    events = sorted(dataset.events, key=lambda event: event.id)
    expected_documents = [expected_document(dataset, event) for event in events]
    index_ids = [document["id"] for document in expected_documents]
    uploaded: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response())
        if (
            request.method == "POST"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/documents"
        ):
            uploaded.extend(json.loads(request.content))
            return httpx2.Response(202, json=task_response(1, "documentAdditionOrUpdate"))
        if request.method == "GET" and request.url.path == "/tasks/1":
            return httpx2.Response(200, json=task_response(1, "documentAdditionOrUpdate"))
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/documents":
            offset = int(request.url.params["offset"])
            limit = int(request.url.params["limit"])
            return httpx2.Response(
                200,
                json={
                    "results": [
                        {"id": index_id} for index_id in index_ids[offset : offset + limit]
                    ],
                    "offset": offset,
                    "limit": limit,
                    "total": len(index_ids),
                },
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    mock_search_transport(handler)

    result = CliRunner().invoke(main, ["search", "reindex"])

    assert result.exit_code == 0, result.output
    assert uploaded == expected_documents


def test_search_reindex_reports_search_failure(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mock_search_transport: MockSearchTransport,
) -> None:
    seed_database(reindex_env(monkeypatch, tmp_path), create_test_models())

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response())
        return httpx2.Response(400, json={"code": "invalid_document"})

    mock_search_transport(handler)

    result = CliRunner().invoke(main, ["search", "reindex"])

    assert result.exit_code == 1
    assert "Failed to index event documents" in result.output


def test_search_reindex_requires_provisioned_index(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mock_search_transport: MockSearchTransport,
) -> None:
    seed_database(reindex_env(monkeypatch, tmp_path), create_test_models())

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(404, json={"code": "index_not_found"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    mock_search_transport(handler)

    result = CliRunner().invoke(main, ["search", "reindex"])

    assert result.exit_code == 1
    assert "quickticket search init-indexes" in result.output
