"""Tests for ticket receipt background tasks."""

from dataclasses import dataclass, field
from email.message import EmailMessage
from html.parser import HTMLParser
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
    assert message["Subject"] == f"Your ticket for {receipt.event.display_name}"

    plain = get_body(message, "plain")
    assert f"Your ticket for {receipt.event.display_name} is confirmed." in plain
    assert "When: Thu, Oct 8, 2026, 7:00 p.m. \u2013 10:00 p.m. UTC" in plain
    assert "Where: Éclair Events - Venue 1, 88 Granville St." in plain
    assert "Total paid: $25.00" in plain
    assert f"Ticket ID: {receipt.ticket.id}" in plain

    html = get_body(message, "html")
    assert receipt.event.display_name in html
    assert f"Hi {receipt.user.first_name}," in html
    assert receipt.event.category in html

    doc = parse_html(html)
    rows = doc.table_rows("receipt-details")
    assert rows["When"] == "Thu, Oct 8, 2026, 7:00 p.m. \u2013 10:00 p.m. UTC"
    assert rows["Where"].startswith("Éclair Events - Venue 1")
    assert "88 Granville St." in rows["Where"]
    assert rows["Organized by"] == "Éclair Events"
    assert rows["Total paid"] == "$25.00"
    assert rows["Ticket ID"] == str(receipt.ticket.id)
    assert "https://www.google.com/maps/dir/?api=1&destination=42.9694548,-81.2127519" in {
        element.attrs.get("href") for element in doc.elements if element.tag == "a"
    }
    assert doc.element_text("title") == message["Subject"]
    assert doc.element_text("code") == str(receipt.ticket.id)
    assert not doc.has_ancestor("pre", "p")
    assert "light dark" in (doc.meta("color-scheme") or "")
    assert "light dark" in (doc.meta("supported-color-schemes") or "")
    assert doc.body_style["font-family"].endswith("sans-serif")

    # The media queries are the only styles a client may drop without losing
    # the layout, so they are what the style block has to carry.
    assert "@media print" in html
    assert "max-width: 480px" in html

    preheader = next(
        element
        for element in doc.elements
        if (element.attrs.get("style") or "").startswith("display: none")
    )
    assert str(receipt.ticket.id) in preheader.text
    heading = doc.find("h1")
    assert heading is not None
    assert doc.elements.index(preheader) < doc.elements.index(heading)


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


VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    },
)


@dataclass(kw_only=True)
class Element:
    tag: str
    attrs: dict[str, str | None]
    parents: tuple[int, ...]
    text: str = ""


class HtmlDocument(HTMLParser):
    """A parsed HTML document, for asserting on its structure.

    Models just enough of HTML to answer what the receipt tests ask: which
    meta tags a document declares, how its body is styled, and what nests
    inside what. Implied end tags are deliberately not applied, so the tree
    mirrors the markup as written; that is what lets a test catch nesting a
    browser would silently repair, such as a ``<pre>`` inside a ``<p>``.
    """

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[Element] = []
        self._open: list[int] = []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        index = len(self.elements)
        self.elements.append(Element(tag=tag, attrs=dict(attrs), parents=tuple(self._open)))
        if tag not in VOID_ELEMENTS:
            self._open.append(index)

    def handle_endtag(self, tag: str) -> None:
        for position in range(len(self._open) - 1, -1, -1):
            if self.elements[self._open[position]].tag == tag:
                del self._open[position:]
                break

    def handle_data(self, data: str) -> None:
        if self._open:
            self.elements[self._open[-1]].text += data

    def find(self, tag: str) -> Element | None:
        """Return the first element with this tag, if any."""
        return next((element for element in self.elements if element.tag == tag), None)

    def element_text(self, tag: str) -> str | None:
        """Return the text of the first element with this tag, if any."""
        element = self.find(tag)
        return None if element is None else element.text

    def text_content(self, element: Element) -> str:
        """Return the text of an element and its descendants, whitespace collapsed."""
        index = self.elements.index(element)
        text = "".join(
            other.text
            for position, other in enumerate(self.elements)
            if position == index or index in other.parents
        )
        return " ".join(text.split())

    def has_ancestor(self, tag: str, ancestor: str) -> bool:
        """Return whether any element is nested inside an ancestor element."""
        return any(
            element.tag == tag
            and any(self.elements[parent].tag == ancestor for parent in element.parents)
            for element in self.elements
        )

    def table_rows(self, class_name: str) -> dict[str, str]:
        """Return a table's rows as a mapping of its first cell to its second."""
        for table_index, element in enumerate(self.elements):
            if element.tag != "table":
                continue
            if class_name not in (element.attrs.get("class") or "").split():
                continue

            rows: dict[str, str] = {}
            for row_index, row in enumerate(self.elements):
                if row.tag != "tr" or table_index not in row.parents:
                    continue

                cells = [
                    self.text_content(cell)
                    for cell in self.elements
                    if cell.tag == "td" and row_index in cell.parents
                ]
                if len(cells) == 2:
                    rows[cells[0]] = cells[1]

            return rows

        return {}

    def meta(self, name: str) -> str | None:
        """Return the content of a ``<meta name="...">`` tag, if declared."""
        for element in self.elements:
            if element.tag == "meta" and element.attrs.get("name") == name:
                return element.attrs.get("content")
        return None

    @property
    def body_style(self) -> dict[str, str]:
        """Return the declarations of the body's inline style attribute."""
        body = self.find("body")
        return parse_style("" if body is None else body.attrs.get("style") or "")


def parse_html(text: str) -> HtmlDocument:
    """Parse rendered HTML so tests can assert on its structure."""
    return HtmlDocument(text)


def parse_style(style: str) -> dict[str, str]:
    """Split a CSS declaration list into a mapping of property to value."""
    declarations: dict[str, str] = {}
    for declaration in style.split(";"):
        name, separator, value = declaration.partition(":")
        if separator and name.strip():
            declarations[name.strip().lower()] = value.strip()
    return declarations
