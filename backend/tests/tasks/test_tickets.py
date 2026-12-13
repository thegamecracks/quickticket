"""Tests for ticket receipt background tasks."""

from dataclasses import dataclass, field
from email.message import EmailMessage
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi_injectable import injectable_scope

from quickticket.dependencies.smtp import get_email_sender
from quickticket.models import Event, Ticket, TicketID, User
from quickticket.tasks.tickets import send_ticket_receipt
from tests.dataset import Dataset
from tests.fixtures.dataset import DatasetLoader


@dataclass(kw_only=True)
class FakeEmailSender:
    messages: list[EmailMessage] = field(default_factory=list)
    error: Exception | None = None

    async def send(self, message: EmailMessage, /) -> None:
        self.messages.append(message)
        if self.error is not None:
            raise self.error


@dataclass(kw_only=True)
class Receipt:
    ticket: Ticket
    event: Event
    user: User


@pytest.fixture
def email_sender(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> FakeEmailSender:
    sender = FakeEmailSender()
    monkeypatch.setitem(app.dependency_overrides, get_email_sender, lambda: sender)
    return sender


@pytest.fixture
async def receipt(dataset: Dataset, dataset_loader: DatasetLoader) -> Receipt:
    await dataset_loader.load()
    ticket = dataset.tickets[0]
    event = next(event for event in dataset.events if event.id == ticket.event_id)
    user = next(user for user in dataset.users if user.id == ticket.user_id)
    return Receipt(ticket=ticket, event=event, user=user)


def get_body(message: EmailMessage, subtype: str) -> str:
    body = message.get_body(preferencelist=(subtype,))
    assert body is not None
    content = body.get_content()
    assert isinstance(content, str)
    return content


async def run_receipt(ticket_id: TicketID) -> None:
    # Mirrors the worker's InjectableTaskExecutor cleanup.
    async with injectable_scope():
        await send_ticket_receipt(ticket_id).run()


async def test_send_ticket_receipt_emails_owner(
    receipt: Receipt,
    email_sender: FakeEmailSender,
) -> None:
    await run_receipt(receipt.ticket.id)

    assert len(email_sender.messages) == 1
    message = email_sender.messages[0]
    assert message["To"] == receipt.user.email
    assert message["Subject"] == f"Ticket receipt for {receipt.event.display_name}"

    plain = get_body(message, "plain")
    assert plain.strip() == (
        f"You've successfully purchased a ticket for {receipt.event.display_name}! "
        "Show HTML for full details."
    )

    html = get_body(message, "html")
    assert receipt.event.display_name in html
    assert f"<code>{receipt.ticket.id}</code>" in html
    assert "<pre>" not in html
    assert "Successfully purchased ticket" in html


async def test_send_ticket_receipt_escapes_event_name(
    dataset: Dataset,
    dataset_loader: DatasetLoader,
    email_sender: FakeEmailSender,
) -> None:
    ticket = dataset.tickets[0]
    event = next(event for event in dataset.events if event.id == ticket.event_id)
    event.display_name = '<script>alert("x")</script>'
    await dataset_loader.load()

    await run_receipt(ticket.id)

    message = email_sender.messages[0]
    html = get_body(message, "html")
    assert "&lt;script&gt;" in html
    assert '<script>alert("x")</script>' not in html
    assert '<script>alert("x")</script>' in get_body(message, "plain")


async def test_send_ticket_receipt_ignores_unknown_ticket(
    email_sender: FakeEmailSender,
) -> None:
    await run_receipt(TicketID(UUID(int=0)))

    assert email_sender.messages == []


async def test_send_ticket_receipt_propagates_send_errors(
    receipt: Receipt,
    email_sender: FakeEmailSender,
) -> None:
    email_sender.error = RuntimeError("SMTP down")

    with pytest.raises(RuntimeError, match="SMTP down"):
        await run_receipt(receipt.ticket.id)

    assert len(email_sender.messages) == 1
