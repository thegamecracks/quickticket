"""Tests for the OpenAPI CLI command."""

import json

from click.testing import CliRunner

from quickticket.cli import main


def test_openapi_prints_the_schema() -> None:
    result = CliRunner().invoke(main, ["openapi"])

    assert result.exit_code == 0
    schema = json.loads(result.output)
    assert schema["info"]["title"] == "QuickTicket"
    assert "/api/auth/login" in schema["paths"]
