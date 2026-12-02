"""Command-line interface for running and managing the backend."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

import click
from fastapi_cli.cli import main as fastapi_main

if TYPE_CHECKING:
    import httpx2

log = logging.getLogger(__name__)


@click.group()
def main() -> None:
    """Start and manage the QuickTicket backend."""


@main.command(
    add_help_option=False,
    context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
)
def dev() -> None:
    """Run the `fastapi dev` command."""
    fastapi_main()


@main.command(
    add_help_option=False,
    context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
)
def run() -> None:
    """Run the `fastapi run` command."""
    fastapi_main()


@main.command()
def openapi() -> None:
    """Print the current OpenAPI schema in JSON format."""
    from quickticket.app import create_app_from_settings  # noqa: PLC0415
    from quickticket.settings import Settings  # noqa: PLC0415

    logging.basicConfig(format="{message}", style="{", level=logging.ERROR)
    app = create_app_from_settings(Settings(_env_file=None))
    schema = app.openapi()
    click.echo(json.dumps(schema, indent=2))


@main.group()
def search() -> None:
    """Manage the search service."""


@search.command("init-key")
def init_key() -> None:
    """Provision the Meilisearch search-only API key."""
    from quickticket.search import provision_search_key  # noqa: PLC0415

    _provision(provision_search_key)


@search.command("init-indexes")
def init_indexes() -> None:
    """Create the search indexes and apply their settings."""
    from quickticket.search import provision_search_indexes  # noqa: PLC0415

    _provision(provision_search_indexes)


def _provision(call: Callable[[httpx2.Client], object]) -> None:
    """Run a provisioning call against the configured Meilisearch instance.

    Search being unconfigured, misconfigured, or unreachable is a deployment
    error here, so it surfaces as a ClickException rather than a traceback.

    """
    import httpx2  # noqa: PLC0415

    from quickticket.search import SearchError  # noqa: PLC0415
    from quickticket.settings import Settings  # noqa: PLC0415

    try:
        settings = Settings()
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc

    if settings.search is None:
        raise click.ClickException("Search is not configured")

    master_api_key = settings.search.master_api_key.get_secret_value()
    logging.basicConfig(format="{message}", style="{", level=logging.INFO)
    try:
        with httpx2.Client(
            base_url=str(settings.search.url),
            headers={"Authorization": f"Bearer {master_api_key}"},
            timeout=5,
        ) as client:
            call(client)
    except SearchError as exc:
        raise click.ClickException(str(exc)) from exc


@main.command()
def worker() -> None:
    """Run the task queue worker."""
    import anyio  # noqa: PLC0415

    from quickticket.worker import run_worker  # noqa: PLC0415

    anyio.run(run_worker)


if __name__ == "__main__":
    main()
