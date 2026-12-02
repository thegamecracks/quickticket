"""Tests for SMTP and logging email senders."""

from email.message import EmailMessage
from typing import Literal
from unittest.mock import AsyncMock

import pytest
from fastapi.datastructures import State

from quickticket.dependencies.smtp import (
    LogEmailSender,
    SMTPEmailSender,
    get_email_sender,
)
from quickticket.settings import Settings, SMTPSettings


def make_smtp_settings(
    *,
    port: int = 587,
    tls: Literal["off", "implicit", "starttls"] = "starttls",
) -> SMTPSettings:
    return SMTPSettings(
        host="smtp.example.com",
        port=port,
        tls=tls,
        username="smtp-user",
        password="smtp-password",  # noqa: S106
        from_email="QuickTicket <tickets@example.com>",
    )


@pytest.fixture
def smtp_settings() -> SMTPSettings:
    return make_smtp_settings()


@pytest.fixture
def message() -> EmailMessage:
    message = EmailMessage()
    message["To"] = "recipient@example.com"
    message["Subject"] = "Test message"
    message.set_content("Hello")
    return message


async def test_get_email_sender_defaults_to_logging(state: State) -> None:
    settings = Settings(_env_file=None, smtp=None)

    sender = await get_email_sender(settings, state)

    assert isinstance(sender, LogEmailSender)
    assert state.email_sender is sender


async def test_get_email_sender_uses_smtp_settings(
    state: State,
    smtp_settings: SMTPSettings,
) -> None:
    settings = Settings(_env_file=None, smtp=smtp_settings)

    sender = await get_email_sender(settings, state)

    assert isinstance(sender, SMTPEmailSender)
    assert sender.smtp_settings is settings.smtp
    assert state.email_sender is sender


async def test_get_email_sender_reuses_cached_sender(
    state: State,
    smtp_settings: SMTPSettings,
) -> None:
    first = await get_email_sender(Settings(_env_file=None, smtp=None), state)
    second = await get_email_sender(Settings(_env_file=None, smtp=smtp_settings), state)

    assert second is first


async def test_get_email_sender_returns_preset_sender(
    state: State,
    smtp_settings: SMTPSettings,
) -> None:
    preset = LogEmailSender()
    state.email_sender = preset

    sender = await get_email_sender(Settings(_env_file=None, smtp=smtp_settings), state)

    assert sender is preset


async def test_log_email_sender_does_not_contact_smtp(
    monkeypatch: pytest.MonkeyPatch,
    message: EmailMessage,
) -> None:
    send_mock = AsyncMock()
    monkeypatch.setattr("quickticket.dependencies.smtp.aiosmtplib.send", send_mock)

    await LogEmailSender().send(message)

    send_mock.assert_not_awaited()


@pytest.mark.parametrize(
    ("tls", "port", "use_tls", "start_tls"),
    [
        ("off", 25, False, False),
        ("implicit", 465, True, False),
        ("starttls", 587, False, True),
    ],
)
async def test_smtp_email_sender_sends_with_settings(
    monkeypatch: pytest.MonkeyPatch,
    message: EmailMessage,
    tls: Literal["off", "implicit", "starttls"],
    port: int,
    *,
    use_tls: bool,
    start_tls: bool,
) -> None:
    smtp_settings = make_smtp_settings(port=port, tls=tls)
    send_mock = AsyncMock(return_value=({}, "250 OK"))
    monkeypatch.setattr("quickticket.dependencies.smtp.aiosmtplib.send", send_mock)

    await SMTPEmailSender(smtp_settings=smtp_settings).send(message)

    send_mock.assert_awaited_once_with(
        message,
        sender="QuickTicket <tickets@example.com>",
        hostname="smtp.example.com",
        port=port,
        username="smtp-user",
        password="smtp-password",  # noqa: S106
        timeout=10,
        use_tls=use_tls,
        start_tls=start_tls,
    )
    assert message["From"] == "QuickTicket <tickets@example.com>"


async def test_smtp_email_sender_preserves_existing_from(
    monkeypatch: pytest.MonkeyPatch,
    message: EmailMessage,
    smtp_settings: SMTPSettings,
) -> None:
    message["From"] = "Other Sender <other@example.com>"
    send_mock = AsyncMock(return_value=({}, "250 OK"))
    monkeypatch.setattr("quickticket.dependencies.smtp.aiosmtplib.send", send_mock)

    await SMTPEmailSender(smtp_settings=smtp_settings).send(message)

    assert message["From"] == "Other Sender <other@example.com>"


async def test_smtp_email_sender_ignores_partial_errors(
    monkeypatch: pytest.MonkeyPatch,
    message: EmailMessage,
    smtp_settings: SMTPSettings,
) -> None:
    send_mock = AsyncMock(return_value=({"bad@example.com": "550"}, "250 OK"))
    monkeypatch.setattr("quickticket.dependencies.smtp.aiosmtplib.send", send_mock)

    await SMTPEmailSender(smtp_settings=smtp_settings).send(message)

    send_mock.assert_awaited_once()
