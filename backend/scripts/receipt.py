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
from uuid import UUID

import anyio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from quickticket.models import Base, TicketID
from quickticket.receipts import load_receipt_ticket, render_receipt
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
    if ticket_id is None:
        rand = random.Random(seed)  # noqa: S311
        ticket_id = rand.choice(dataset.tickets).id

    # Seed the same in-memory database the tests use, so that the relationships
    # the template reads through are loaded by the session rather than wired by
    # hand here.
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        make_session = async_sessionmaker(engine, expire_on_commit=False)
        async with make_session.begin() as session:
            dataset.add_all(session)

        async with make_session() as session:
            ticket = await load_receipt_ticket(session, ticket_id)
            if ticket is None:
                raise SystemExit(f"No ticket in the test data has ID {ticket_id}")

            print(await render_receipt(ticket))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    anyio.run(main)
