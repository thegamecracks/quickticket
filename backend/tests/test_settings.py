"""Tests for application settings loaded from the environment.

The search section is optional as a group, but when configured it must carry a
master key long enough for Meilisearch, so these tests cover both cases.

"""

import json
import runpy
import sys
from pathlib import Path

import pytest
from pydantic import HttpUrl

from quickticket.settings import FrontendSettings, Settings, SMTPSettings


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


def test_frontend_rejects_unmatched_default_redirect_uri() -> None:
    with pytest.raises(ValueError, match="default_redirect_uri does not match"):
        FrontendSettings(
            default_redirect_uri="https://elsewhere.example/",
            redirect_uris=[HttpUrl("https://test/*")],
        )


@pytest.mark.parametrize(
    ("port", "tls"),
    [(465, "implicit"), (587, "starttls")],
)
def test_smtp_infers_tls_from_port(port: int, tls: str) -> None:
    settings = SMTPSettings(
        host="smtp.example",
        port=port,
        username="user",
        password="pass",  # noqa: S106
        from_email="noreply@example.com",
    )

    assert settings.tls == tls


def test_smtp_rejects_port_without_tls_mode() -> None:
    with pytest.raises(ValueError, match="Cannot infer SMTP TLS mode"):
        SMTPSettings(
            host="smtp.example",
            port=25,
            username="user",
            password="pass",  # noqa: S106
            from_email="noreply@example.com",
        )


def test_smtp_explicit_tls_overrides_port() -> None:
    settings = SMTPSettings(
        host="smtp.example",
        port=25,
        tls="off",
        username="user",
        password="pass",  # noqa: S106
        from_email="noreply@example.com",
    )

    assert settings.tls == "off"


def test_settings_module_prints_current_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delitem(sys.modules, "quickticket.settings")

    runpy.run_module("quickticket.settings", run_name="__main__")

    output = json.loads(capsys.readouterr().out)
    assert output["security"]["allowed_hosts"] == ["127.0.0.1", "localhost"]
