"""Render an HTML ticket receipt to stdout using a ticket from the test data.

```bash
uv run -m scripts.receipt --help
uv run -m scripts.receipt --seed 1234
uv run -m scripts.receipt --ticket d8ee2ce3-c2be-4d87-ac4b-14b0e803ef0a
```

## For agents

You can render the receipt with [agent-browser](https://agent-browser.dev/):

```bash
uv run -m scripts.receipt | base64 -w0 | xargs -I{} agent-browser open "data:text/html;base64,{}"
agent-browser read
agent-browser screenshot
```

"""

import argparse
import random
from collections.abc import Collection
from uuid import UUID

import anyio

from quickticket.models import TicketID
from quickticket.templates import get_template
from scripts._console import MarkdownHelpFormatter
from tests.dataset import create_test_models


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=MarkdownHelpFormatter,
    )
    ticket_group = parser.add_mutually_exclusive_group()
    ticket_group.add_argument(
        "--seed",
        help="Render a random ticket with this seed (default: random)",
        type=float,
    )
    ticket_group.add_argument(
        "--ticket",
        dest="ticket_id",
        help="Render a specific ticket by ID",
        type=UUID,
    )

    args = parser.parse_args()
    seed: float | None = args.seed
    ticket_id: TicketID | None = args.ticket_id

    dataset = create_test_models()

    if ticket_id is not None:
        ticket = find(dataset.tickets, id=ticket_id)
    else:
        rand = random.Random(seed)  # noqa: S311
        ticket = rand.choice(dataset.tickets)

    event = find(dataset.events, id=ticket.event_id)
    venue = find(dataset.venues, id=event.venue_id)
    user = find(dataset.users, id=ticket.user_id)

    # The dataset only links entities by foreign key, so attach the resolved
    # relationships that the template expects to read through.
    event.venue = venue
    ticket.event = event
    ticket.user = user

    template = get_template("email/tickets/receipt.html.j2")
    content = await template.render_async(ticket=ticket)
    print(content)


def find[K, V](elements: Collection[V], **attributes: K) -> V:
    """Return the first value matching each attribute."""
    missing = object()
    for e in elements:
        matched = True

        for attr_name, expected in attributes.items():
            e_value = getattr(e, attr_name, missing)
            if e_value is missing:
                matched = False
                break
            if e_value != expected:
                matched = False
                break

        if matched:
            return e

    attrs = ", ".join(f"{k}={v}" for k, v in attributes.items())
    raise ValueError(f"Failed to find element matching {attrs}")


if __name__ == "__main__":
    anyio.run(main)
