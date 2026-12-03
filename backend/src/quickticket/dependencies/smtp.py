"""Email sender implementations and dependency."""

import logging
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Annotated, Protocol, cast

import aiosmtplib
from fastapi import Depends

from quickticket.dependencies.state import SettingsDep, StateDep
from quickticket.settings import SMTPSettings

__all__ = (
    "EmailSender",
    "LogEmailSender",
    "SMTPEmailSender",
    "get_email_sender",
)

log = logging.getLogger(__name__)


class EmailSender(Protocol):
    async def send(self, message: EmailMessage, /) -> object: ...


@dataclass(kw_only=True, repr=False)
class SMTPEmailSender(EmailSender):
    smtp_settings: SMTPSettings

    async def send(self, message: EmailMessage) -> None:
        sender = str(self.smtp_settings.from_email)
        if "From" not in message:
            message["From"] = sender

        errors, response = await aiosmtplib.send(
            message,
            sender=sender,
            hostname=self.smtp_settings.host,
            port=self.smtp_settings.port,
            username=self.smtp_settings.username.get_secret_value(),
            password=self.smtp_settings.password.get_secret_value(),
            timeout=10,
            use_tls=self.smtp_settings.tls == "implicit",
            start_tls=self.smtp_settings.tls == "starttls",
        )

        log.debug("Sent email with response: %r", response, stacklevel=2)
        if errors:
            log.debug(
                "Received %d email errors: %r",
                len(errors),
                list(errors.values()),
                stacklevel=2,
            )


@dataclass(kw_only=True, repr=False)
class LogEmailSender(EmailSender):
    async def send(self, message: EmailMessage) -> None:
        log.info("Would send email", stacklevel=2)


async def get_email_sender(settings: SettingsDep, state: StateDep) -> EmailSender:
    email_sender = cast(EmailSender | None, getattr(state, "email_sender", None))
    if email_sender is not None:
        return email_sender

    if settings.smtp is not None:
        email_sender = SMTPEmailSender(smtp_settings=settings.smtp)
    else:
        email_sender = LogEmailSender()

    state.email_sender = email_sender
    return email_sender


EmailSenderDep = Annotated[EmailSender, Depends(get_email_sender)]
