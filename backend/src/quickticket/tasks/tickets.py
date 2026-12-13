"""Background tasks for sending ticket emails."""

import logging
from email.message import EmailMessage

from asynctasq import task
from fastapi_injectable import injectable

from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.smtp import EmailSenderDep
from quickticket.models import TicketID
from quickticket.receipts import load_receipt_ticket, receipt_subject, render_receipt

log = logging.getLogger(__name__)


@task
@injectable
async def send_ticket_receipt(
    ticket_id: TicketID,
    session: AsyncSessionDep,
    email: EmailSenderDep,
) -> None:
    ticket = await load_receipt_ticket(session, ticket_id)
    if ticket is None:
        log.debug("Invalid ticket ID received, ignoring")
        return

    message = EmailMessage()
    message["To"] = ticket.user.email
    message["Subject"] = receipt_subject(ticket)
    message.set_content(
        f"You've successfully purchased a ticket for {ticket.event.display_name}! "
        f"Show HTML for full details.",
    )
    message.add_alternative(await render_receipt(ticket), subtype="html")

    await email.send(message)
