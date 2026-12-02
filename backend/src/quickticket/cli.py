"""Command-line interface for running and managing the backend."""

import json
import logging

import click
from fastapi_cli.cli import main as fastapi_main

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
    """Provision the search-only Typesense API key."""
    import httpx2  # noqa: PLC0415
    from pydantic import ValidationError  # noqa: PLC0415

    from quickticket.search import SearchKeyError, provision_search_key  # noqa: PLC0415
    from quickticket.settings import Settings  # noqa: PLC0415

    try:
        settings = Settings()
    except ValidationError as exc:
        raise click.ClickException(str(exc)) from exc
    if settings.search is None:
        raise click.ClickException(
            "Search is not configured. Set BACKEND__SEARCH__URL, "
            "BACKEND__SEARCH__PUBLIC_URL, and BACKEND__SEARCH__API_KEY.",
        )
    if settings.search.admin_api_key is None:
        raise click.ClickException("BACKEND__SEARCH__ADMIN_API_KEY is not set")

    logging.basicConfig(format="{message}", style="{", level=logging.INFO)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    try:
        with httpx2.Client(
            base_url=str(settings.search.url),
            headers={
                "X-TYPESENSE-API-KEY": settings.search.admin_api_key.get_secret_value(),
            },
            timeout=5,
        ) as client:
            provision_search_key(
                client,
                api_key=settings.search.api_key.get_secret_value(),
            )
    except SearchKeyError as exc:
        raise click.ClickException(str(exc)) from exc


@main.command()
def worker() -> None:
    """Run the task queue worker."""
    import anyio  # noqa: PLC0415

    from quickticket.worker import run_worker  # noqa: PLC0415

    anyio.run(run_worker)


if __name__ == "__main__":
    main()
