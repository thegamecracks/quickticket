"""Loading and rendering of ticket receipts.

The receipt email is assembled in three places: the background task that
sends it, the script that renders one for local preview, and the template
itself. Keeping the template path, the subject, and the eager loading of
every relationship the template reads through in one module stops those
three from drifting apart.

"""

from datetime import UTC

from babel.dates import format_datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from quickticket.models import Event, Ticket, TicketID, Venue
from quickticket.models.money import DISPLAY_LOCALE
from quickticket.templates import get_template

__all__ = (
    "TEMPLATE",
    "format_event_time",
    "load_receipt_ticket",
    "receipt_subject",
    "render_receipt",
    "render_receipt_text",
    "venue_directions_url",
)

TEMPLATE = "email/tickets/receipt.html.j2"
"""The template rendering a ticket's HTML receipt."""

EVENT_TIME_FORMAT = "EEE, MMM d, y, h:mm a"
EVENT_END_TIME_FORMAT = "h:mm a"
TIME_RANGE_SEPARATOR = "\N{EN DASH}"
MAPS_DIRECTIONS_URL = "https://www.google.com/maps/dir/"


def receipt_subject(ticket: Ticket) -> str:
    """Return the subject line of a ticket's receipt.

    The subject is derived from the same ticket as the receipt body so that it
    cannot fall out of step with what the recipient reads.

    :param ticket: The ticket the receipt is for.
    :returns: The subject line for the receipt email.
    """
    return f"Your ticket for {ticket.event.display_name}"


async def load_receipt_ticket(
    session: AsyncSession,
    ticket_id: TicketID,
) -> Ticket | None:
    """Load a ticket with the relationships its receipt reads through.

    Async sessions cannot lazy-load, so a relationship the template follows
    must be eager-loaded here first. The receipt script loads tickets the same
    way, so extending the template only requires extending this list.

    :param session: The session to load the ticket from.
    :param ticket_id: The ID of the ticket to load.
    :returns: The ticket, or :data:`None` if no ticket has that ID.
    """
    return await session.get(
        Ticket,
        ticket_id,
        options=[
            joinedload(Ticket.event).joinedload(Event.venue).joinedload(Venue.organization),
            joinedload(Ticket.user),
        ],
    )


async def render_receipt(ticket: Ticket) -> str:
    """Render the HTML receipt of a ticket.

    :param ticket: The ticket to render, with its relationships loaded.
    :returns: The rendered HTML document.
    """
    template = get_template(TEMPLATE)
    return await template.render_async(
        ticket=ticket,
        event_time=format_event_time(ticket.event),
        directions_url=venue_directions_url(ticket.event.venue),
    )


def format_event_time(event: Event) -> str:
    """Format when an event happens, labelled with its timezone.

    Attendees can be in any timezone while a venue carries none of its own, so
    times are shown in UTC and labelled as such rather than presented as local
    time that would be wrong for most recipients.

    :param event: The event to format the time range of.
    :returns: The start and end time, e.g.
        ``Thu, Oct 8, 2026, 7:00 p.m. \u2013 10:00 p.m. UTC``.
    """
    starts_at = event.starts_at.astimezone(UTC)
    ends_at = event.ends_at.astimezone(UTC)
    same_day = starts_at.date() == ends_at.date()

    start = format_datetime(starts_at, EVENT_TIME_FORMAT, locale=DISPLAY_LOCALE)
    end_format = EVENT_END_TIME_FORMAT if same_day else EVENT_TIME_FORMAT
    end = format_datetime(ends_at, end_format, locale=DISPLAY_LOCALE)

    return f"{start} {TIME_RANGE_SEPARATOR} {end} UTC"


def venue_directions_url(venue: Venue) -> str | None:
    """Return a link to directions to a venue, if it has a location.

    A venue without a location is virtual, so there is nowhere to point at.

    :param venue: The venue to link directions to.
    :returns: The directions URL, or :data:`None` for a virtual venue.
    """
    coords = venue.location_coords
    if coords is None:
        return None
    return f"{MAPS_DIRECTIONS_URL}?api=1&destination={coords.lat},{coords.lng}"


def render_receipt_text(ticket: Ticket) -> str:
    """Render the plain text alternative of a ticket's receipt.

    Clients that cannot render HTML get the same facts as the HTML receipt,
    without any of its markup or styling.

    :param ticket: The ticket to render, with its relationships loaded.
    :returns: The plain text body of the receipt.
    """
    event = ticket.event
    venue = event.venue

    lines = [
        f"Hi {ticket.user.first_name},",
        "",
        f"Your ticket for {event.display_name} is confirmed.",
        "",
        f"When: {format_event_time(event)}",
        f"Where: {venue.display_name}, {venue.location_name}",
    ]

    directions_url = venue_directions_url(venue)
    if directions_url is not None:
        lines.append(f"Directions: {directions_url}")

    lines += [
        f"Organized by {venue.organization.display_name}",
        "",
        f"Total paid: {ticket.paid_cost}",
        f"Ticket ID: {ticket.id}",
        "",
        "You received this email because you purchased a ticket with QuickTicket.",
        "QuickTicket \u00b7 COMP231 Term Project",
    ]

    return "\n".join(lines)
