import pytest

from quickticket.settings import Settings


def test_search_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND__SEARCH__URL", "http://search:8108")
    monkeypatch.setenv("BACKEND__SEARCH__PUBLIC_URL", "http://127.0.0.1:8108")
    monkeypatch.setenv("BACKEND__SEARCH__ADMIN_API_KEY", "admin-key")
    monkeypatch.setenv("BACKEND__SEARCH__API_KEY", "new-search-key")

    settings = Settings(_env_file=None)

    assert settings.search is not None
    assert str(settings.search.url) == "http://search:8108/"
    assert str(settings.search.public_url) == "http://127.0.0.1:8108/"
    assert settings.search.admin_api_key is not None
    assert settings.search.admin_api_key.get_secret_value() == "admin-key"
    assert settings.search.api_key.get_secret_value() == "new-search-key"


def test_search_settings_allows_missing_admin_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND__SEARCH__URL", "http://search:8108")
    monkeypatch.setenv("BACKEND__SEARCH__PUBLIC_URL", "http://127.0.0.1:8108")
    monkeypatch.setenv("BACKEND__SEARCH__API_KEY", "new-search-key")
    monkeypatch.delenv("BACKEND__SEARCH__ADMIN_API_KEY", raising=False)

    settings = Settings(_env_file=None)

    assert settings.search is not None
    assert settings.search.admin_api_key is None


def test_search_settings_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "BACKEND__SEARCH__URL",
        "BACKEND__SEARCH__PUBLIC_URL",
        "BACKEND__SEARCH__ADMIN_API_KEY",
        "BACKEND__SEARCH__API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.search is None
