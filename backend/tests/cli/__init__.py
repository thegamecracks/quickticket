"""Command-line interface tests.

These invoke ``quickticket.cli`` commands through ``click.testing.CliRunner``
and assert their exit codes and output. External clients are patched at the
boundary so the tests never reach a real service.

"""
