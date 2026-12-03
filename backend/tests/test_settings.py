"""Tests for application settings loaded from the environment.

The search section is optional as a group, but when configured it must carry a
master key long enough for Meilisearch, so these tests cover both cases.

"""

import pytest

from quickticket.settings import Settings


def test_search_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND__SEARCH__URL", "http://search:7700")
    monkeypatch.setenv("BACKEND__SEARCH__PUBLIC_URL", "http://127.0.0.1:7700")
    monkeypatch.setenv("BACKEND__SEARCH__MASTER_API_KEY", "SearchMasterAPIKey")

    settings = Settings(_env_file=None)

    assert settings.search is not None
    assert str(settings.search.url) == "http://search:7700/"
    assert str(settings.search.public_url) == "http://127.0.0.1:7700/"
    assert settings.search.master_api_key.get_secret_value() == "SearchMasterAPIKey"


def test_search_settings_rejects_short_master_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BACKEND__SEARCH__URL", "http://search:7700")
    monkeypatch.setenv("BACKEND__SEARCH__PUBLIC_URL", "http://127.0.0.1:7700")
    monkeypatch.setenv("BACKEND__SEARCH__MASTER_API_KEY", "short")

    with pytest.raises(ValueError, match="master_api_key"):
        Settings(_env_file=None)


def test_search_settings_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "BACKEND__SEARCH__URL",
        "BACKEND__SEARCH__PUBLIC_URL",
        "BACKEND__SEARCH__MASTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.search is None
