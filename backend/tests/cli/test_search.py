from pathlib import Path
from typing import Self

import pytest
from click.testing import CliRunner

from quickticket.cli import main
from quickticket.search import SEARCH_KEY_UID, SearchIndexError, SearchKeyError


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


def test_init_key_requires_search_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in (
        "BACKEND__SEARCH__URL",
        "BACKEND__SEARCH__PUBLIC_URL",
        "BACKEND__SEARCH__MASTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 1
    assert "Search is not configured" in result.output


def test_init_key_reports_invalid_search_settings(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BACKEND__SEARCH__MASTER_API_KEY", "short")

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 1
    assert "master_api_key" in result.output


def test_init_key_provisions_key(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[tuple[dict[str, object], str]] = []

    def fake_provision(client: FakeClient) -> str:
        calls.append((client.kwargs, "uid"))
        return SEARCH_KEY_UID

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr("quickticket.search.provision_search_key", fake_provision)

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 0
    assert calls == [
        (
            {
                "base_url": "http://search:7700/",
                "headers": {"Authorization": "Bearer SearchMasterAPIKey"},
                "timeout": 5,
            },
            "uid",
        ),
    ]


def test_init_key_reports_provisioning_failure(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fake_provision(client: FakeClient) -> str:
        raise SearchKeyError("Meilisearch is unreachable")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr("quickticket.search.provision_search_key", fake_provision)

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 1
    assert "Meilisearch is unreachable" in result.output


def test_init_indexes_provisions_indexes(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[dict[str, object]] = []

    def fake_provision(client: FakeClient) -> None:
        calls.append(client.kwargs)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr("quickticket.search.provision_search_indexes", fake_provision)

    result = CliRunner().invoke(main, ["search", "init-indexes"])

    assert result.exit_code == 0
    assert calls == [
        {
            "base_url": "http://search:7700/",
            "headers": {"Authorization": "Bearer SearchMasterAPIKey"},
            "timeout": 5,
        },
    ]


def test_init_indexes_requires_search_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in (
        "BACKEND__SEARCH__URL",
        "BACKEND__SEARCH__PUBLIC_URL",
        "BACKEND__SEARCH__MASTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    result = CliRunner().invoke(main, ["search", "init-indexes"])

    assert result.exit_code == 1
    assert "Search is not configured" in result.output


def test_init_indexes_reports_provisioning_failure(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fake_provision(client: FakeClient) -> None:
        raise SearchIndexError("Meilisearch is unreachable")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr("quickticket.search.provision_search_indexes", fake_provision)

    result = CliRunner().invoke(main, ["search", "init-indexes"])

    assert result.exit_code == 1
    assert "Meilisearch is unreachable" in result.output
