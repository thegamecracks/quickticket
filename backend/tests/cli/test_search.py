from pathlib import Path
from typing import Protocol, Self

import httpx2
import pytest
from click.testing import CliRunner

from quickticket.cli import main
from quickticket.search import (
    SearchError,
    SearchIndexError,
    SearchKeyError,
    provision_search_indexes,
    provision_search_key,
)

SEARCH_CLIENT_KWARGS = {
    "base_url": "http://search:7700/",
    "headers": {"Authorization": "Bearer SearchMasterAPIKey"},
    "timeout": 5,
}
"""The client every provisioning command builds from the search settings."""

SUBCOMMANDS = pytest.mark.parametrize("subcommand", ["init-key", "init-indexes"])

PROVISIONERS = pytest.mark.parametrize(
    ("subcommand", "provision"),
    [
        pytest.param("init-key", provision_search_key, id="init-key"),
        pytest.param("init-indexes", provision_search_indexes, id="init-indexes"),
    ],
)


class Provisioner(Protocol):
    """A provisioning function a search command hands to `_provision`."""

    __name__: str

    def __call__(self, client: httpx2.Client) -> object: ...


class FakeClient:
    """Stand in for httpx2.Client so the CLI test can inspect its kwargs."""

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        pass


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
    provision: Provisioner,
) -> None:
    calls: list[dict[str, object]] = []

    def fake_provision(client: FakeClient) -> None:
        calls.append(client.kwargs)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr(f"quickticket.search.{provision.__name__}", fake_provision)

    result = CliRunner().invoke(main, ["search", subcommand])

    assert result.exit_code == 0
    assert calls == [SEARCH_CLIENT_KWARGS]


@pytest.mark.parametrize(
    ("subcommand", "provision", "error"),
    [
        pytest.param("init-key", provision_search_key, SearchKeyError, id="init-key"),
        pytest.param(
            "init-indexes",
            provision_search_indexes,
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
    provision: Provisioner,
    error: type[SearchError],
) -> None:
    def fake_provision(client: FakeClient) -> None:
        raise error("Meilisearch is unreachable")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr(f"quickticket.search.{provision.__name__}", fake_provision)

    result = CliRunner().invoke(main, ["search", subcommand])

    assert result.exit_code == 1
    assert "Meilisearch is unreachable" in result.output
