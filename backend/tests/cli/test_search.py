"""Tests for the search provisioning commands.

The commands create the search-only key and indexes in a running Meilisearch
instance. These tests invoke them through the CLI and replace the search
backend with a fake, covering argument handling, settings validation, and
error reporting without a server.

"""

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest
from click.testing import CliRunner
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from quickticket.cli import main
from quickticket.models import Base
from quickticket.search import (
    EVENTS_INDEX_UID,
    SearchError,
    SearchIndexError,
    SearchKeyError,
    SearchProvisioner,
)
from quickticket.search._backends import SearchRejected
from quickticket.settings import SearchSettings
from tests.dataset import Dataset, create_test_models
from tests.search.fakes import FakeSearchBackend, an_index

SUBCOMMANDS = pytest.mark.parametrize("subcommand", ["init-key", "init-indexes", "reindex"])

PROVISIONERS = pytest.mark.parametrize(
    ("subcommand", "provision"),
    [
        pytest.param("init-key", "key", id="init-key"),
        pytest.param("init-indexes", "indexes", id="init-indexes"),
    ],
)


@pytest.fixture
def search_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND__SEARCH__URL", "http://search:7700")
    monkeypatch.setenv("BACKEND__SEARCH__PUBLIC_URL", "http://127.0.0.1:7700")
    monkeypatch.setenv("BACKEND__SEARCH__MASTER_API_KEY", "SearchMasterAPIKey")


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
    built: list[SearchSettings] = []
    fake = FakeSearchBackend()

    async def fake_provision(self: SearchProvisioner) -> None:
        calls.append(provision)

    def install(settings: SearchSettings) -> FakeSearchBackend:
        built.append(settings)
        return fake

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("quickticket.search.request.MeilisearchBackend", install)
    monkeypatch.setattr(SearchProvisioner, provision, fake_provision)

    result = CliRunner().invoke(main, ["search", subcommand])

    assert result.exit_code == 0
    assert [str(settings.url) for settings in built] == ["http://search:7700/"]
    assert calls == [provision]


@pytest.mark.parametrize(
    ("subcommand", "provision", "error"),
    [
        pytest.param("init-key", "key", SearchKeyError, id="init-key"),
        pytest.param(
            "init-indexes",
            "indexes",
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
    async def fake_provision(self: SearchProvisioner) -> None:
        raise error("Meilisearch is unreachable")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "quickticket.search.request.MeilisearchBackend",
        lambda settings: FakeSearchBackend(),
    )
    monkeypatch.setattr(SearchProvisioner, provision, fake_provision)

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
    mock_search_backend: Callable[[FakeSearchBackend], FakeSearchBackend],
) -> None:
    dataset = create_test_models()
    seed_database(reindex_env(monkeypatch, tmp_path), dataset)
    events = sorted(dataset.events, key=lambda event: event.id)
    index_ids = [str(event.id) for event in events]
    fake = mock_search_backend(
        FakeSearchBackend(
            indexes={EVENTS_INDEX_UID: an_index()},
            documents={EVENTS_INDEX_UID: {index_id: {"id": index_id} for index_id in index_ids}},
        ),
    )

    result = CliRunner().invoke(main, ["search", "reindex"])

    assert result.exit_code == 0, result.output
    uploaded = [
        document for call in fake.calls if call[0] == "add_documents" for document in call[2]
    ]
    assert [document["id"] for document in uploaded] == index_ids


def test_search_reindex_reports_search_failure(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mock_search_backend: Callable[[FakeSearchBackend], FakeSearchBackend],
) -> None:
    seed_database(reindex_env(monkeypatch, tmp_path), create_test_models())
    fake = mock_search_backend(FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index()}))
    fake.fail_next("add_documents", SearchRejected(400, "invalid_document"))

    result = CliRunner().invoke(main, ["search", "reindex"])

    assert result.exit_code == 1
    assert "Failed to index documents" in result.output


def test_search_reindex_requires_provisioned_index(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mock_search_backend: Callable[[FakeSearchBackend], FakeSearchBackend],
) -> None:
    seed_database(reindex_env(monkeypatch, tmp_path), create_test_models())
    mock_search_backend(FakeSearchBackend())

    result = CliRunner().invoke(main, ["search", "reindex"])

    assert result.exit_code == 1
    assert "quickticket search init-indexes" in result.output
