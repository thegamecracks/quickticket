"""Tests for the search provisioning commands.

The commands create the search-only key and indexes in a running Meilisearch
instance. These tests invoke them through the CLI and patch the SDK's HTTP
client, covering argument handling, settings validation, and error reporting
without a server.

"""

from pathlib import Path
from typing import ClassVar

import pytest
from click.testing import CliRunner

from quickticket.cli import main
from quickticket.search import (
    CLIENT_TIMEOUT,
    SearchClient,
    SearchError,
    SearchIndexError,
    SearchKeyError,
)

CLIENT_KWARGS = {"base_url": "http://search:7700/", "timeout": CLIENT_TIMEOUT}
"""The keyword arguments every provisioning command builds its HTTP client with."""

SUBCOMMANDS = pytest.mark.parametrize("subcommand", ["init-key", "init-indexes"])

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
