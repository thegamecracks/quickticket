"""Command-line interface for running and managing the backend."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING

import click
from fastapi_cli.cli import main as fastapi_main

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from quickticket.search import SearchProvisioner
    from quickticket.settings import SearchSettings, Settings

    ProvisionCall = Callable[[SearchProvisioner], Awaitable[object]]
    """A `SearchProvisioner` method that provisions something on the instance."""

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
    from quickticket.search import SearchProvisioner  # noqa: PLC0415

    _provision(SearchProvisioner.key)


@search.command("init-indexes")
def init_indexes() -> None:
    """Create the search indexes and apply their settings."""
    from quickticket.search import SearchProvisioner  # noqa: PLC0415

    _provision(SearchProvisioner.indexes)


@search.command("reindex")
def reindex() -> None:
    """Rebuild the events search index from the database."""
    from fastapi_injectable import async_get_injected_obj  # noqa: PLC0415

    from quickticket.app import create_app_for_dependency_injection  # noqa: PLC0415
    from quickticket.dependencies.db import get_async_sessionmaker  # noqa: PLC0415
    from quickticket.search import (  # noqa: PLC0415
        EventIndex,
        SearchError,
        SearchRequest,
        reindex_events,
    )

    settings = _load_settings()
    search = _require_search(settings)

    async def rebuild() -> None:
        async with create_app_for_dependency_injection(settings):
            make_session = await async_get_injected_obj(get_async_sessionmaker)
            async with (
                SearchRequest.open(search) as request,
                make_session.begin() as session,
            ):
                await reindex_events(session, EventIndex(request=request))

    logging.basicConfig(format="{message}", style="{", level=logging.INFO)
    try:
        asyncio.run(rebuild())
    except SearchError as exc:
        raise click.ClickException(str(exc)) from exc


def _provision(call: ProvisionCall) -> None:
    """Run a provisioning call against the configured Meilisearch instance.

    Search being unconfigured, misconfigured, or unreachable is a deployment
    error here, so it surfaces as a ClickException rather than a traceback.

    """
    from quickticket.search import (  # noqa: PLC0415
        SearchError,
        SearchProvisioner,
        SearchRequest,
    )

    search = _require_search(_load_settings())

    async def provision() -> None:
        async with SearchRequest.open(search) as request:
            await call(SearchProvisioner(request=request))

    logging.basicConfig(format="{message}", style="{", level=logging.INFO)
    try:
        # Would use anyio.run(), but it conflicts with session-scoped event loop in tests
        asyncio.run(provision())
    except SearchError as exc:
        raise click.ClickException(str(exc)) from exc


def _load_settings() -> Settings:
    """Load the backend settings, reporting invalid values as a CLI error."""
    from quickticket.settings import Settings  # noqa: PLC0415

    try:
        return Settings()
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc


def _require_search(settings: Settings) -> SearchSettings:
    """Return the search settings, reporting an unconfigured service as a CLI error."""
    if settings.search is None:
        raise click.ClickException("Search is not configured")

    return settings.search


@main.command()
def worker() -> None:
    """Run the task queue worker."""
    import anyio  # noqa: PLC0415

    from quickticket.worker import run_worker  # noqa: PLC0415

    anyio.run(run_worker)


if __name__ == "__main__":
    main()
