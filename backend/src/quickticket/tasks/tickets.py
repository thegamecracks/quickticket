"""Background tasks for sending ticket emails."""

import logging
from email.message import EmailMessage

from asynctasq import task
from fastapi_injectable import injectable
from sqlalchemy.orm import selectinload

from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.smtp import EmailSenderDep
from quickticket.models import Ticket, TicketID
from quickticket.templates import get_template

log = logging.getLogger(__name__)


@task
@injectable
async def send_ticket_receipt(
    ticket_id: TicketID,
    session: AsyncSessionDep,
    email: EmailSenderDep,
) -> None:
    ticket = await session.get(
        Ticket,
        ticket_id,
        options=[selectinload(Ticket.event), selectinload(Ticket.user)],
    )
    if ticket is None:
        log.debug("Invalid ticket ID received, ignoring")
        return

    message = EmailMessage()
    message["To"] = ticket.user.email
    message["Subject"] = f"Ticket receipt for {ticket.event.display_name}"
    message.set_content(
        f"You've successfully purchased a ticket for {ticket.event.display_name}! "
        f"Show HTML for full details.",
    )
    template = get_template("email/tickets/receipt.html.j2")
    content = await template.render_async(ticket=ticket)
    message.add_alternative(content, subtype="html")

    await email.send(message)
