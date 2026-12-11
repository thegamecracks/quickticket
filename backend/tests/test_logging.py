"""Tests for logging configuration."""

import io
import logging
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TextIO, cast

import pytest
from rich.logging import RichHandler

from quickticket.logging import (
    LogVerbosity,
    is_docker,
    setup_logging,
    stream_supports_colour,
)

LOGGERS = (
    "",
    "quickticket",
    "sqlalchemy.engine",
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
)


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """Restore every logger setup_logging touches."""
    saved = {
        name: (logger.level, logger.handlers[:], logger.propagate)
        for name in LOGGERS
        if (logger := logging.getLogger(name))
    }
    yield
    for name, (level, handlers, propagate) in saved.items():
        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.handlers[:] = handlers
        logger.propagate = propagate


@pytest.fixture(autouse=True)
def clear_docker_cache() -> Iterator[None]:
    is_docker.cache_clear()
    yield
    is_docker.cache_clear()


@pytest.mark.parametrize(
    ("verbosity", "root", "project", "sqlalchemy"),
    [
        (LogVerbosity.MINIMAL, logging.WARNING, logging.NOTSET, logging.NOTSET),
        (LogVerbosity.PROJECT_INFO, logging.WARNING, logging.INFO, logging.NOTSET),
        (LogVerbosity.GLOBAL_INFO, logging.INFO, logging.INFO, logging.NOTSET),
        (LogVerbosity.PROJECT_DEBUG, logging.INFO, logging.DEBUG, logging.NOTSET),
        (LogVerbosity.PROJECT_QUERIES, logging.INFO, logging.DEBUG, logging.INFO),
        (LogVerbosity.GLOBAL_DEBUG, logging.DEBUG, logging.DEBUG, logging.INFO),
    ],
)
def test_setup_logging_levels(
    verbosity: LogVerbosity,
    root: int,
    project: int,
    sqlalchemy: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("quickticket.logging.is_docker", lambda: False)

    setup_logging(verbosity=verbosity)

    assert logging.getLogger().level == root
    assert logging.getLogger("quickticket").level == project
    assert logging.getLogger("sqlalchemy.engine").level == sqlalchemy
    assert isinstance(logging.getLogger().handlers[-1], RichHandler)


@pytest.mark.parametrize(
    ("colour", "expected"),
    [
        (True, True),
        (False, False),
    ],
)
def test_setup_logging_uses_stream_handler_in_docker(
    *,
    colour: bool,
    expected: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("quickticket.logging.is_docker", lambda: True)
    monkeypatch.setattr("quickticket.logging.stream_supports_colour", lambda _: colour)

    setup_logging(verbosity=LogVerbosity.PROJECT_INFO)

    handler = logging.getLogger().handlers[-1]
    assert type(handler) is logging.StreamHandler
    record = logging.LogRecord("quickticket", logging.INFO, __file__, 1, "hello", None, None)
    output = handler.format(record)
    assert ("\x1b[" in output) is expected
    assert "quickticket" in output


@pytest.mark.parametrize(
    ("env", "tty", "platform", "docker", "expected"),
    [
        ({"FORCE_COLOR": "1"}, False, "linux", False, True),
        ({"NO_COLOR": "1"}, True, "linux", False, False),
        ({}, False, "linux", False, False),
        ({}, True, "linux", False, True),
        ({}, False, "linux", True, True),
        ({"PYCHARM_HOSTED": "1"}, True, "linux", False, True),
        ({"PYCHARM_HOSTED": "1"}, False, "linux", False, False),
        ({"TERM_PROGRAM": "vscode"}, True, "linux", False, True),
        ({"ANSICON": "1"}, True, "win32", False, True),
        ({"WT_SESSION": "1"}, True, "win32", False, True),
        ({}, True, "win32", False, False),
        ({"ANSICON": "1"}, False, "win32", False, False),
    ],
)
def test_stream_supports_colour(
    *,
    env: dict[str, str],
    tty: bool,
    platform: str,
    docker: bool,
    expected: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "FORCE_COLOR",
        "NO_COLOR",
        "PYCHARM_HOSTED",
        "TERM_PROGRAM",
        "ANSICON",
        "WT_SESSION",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr("quickticket.logging.is_docker", lambda: docker)

    assert stream_supports_colour(cast("TextIO", _Stream(tty=tty))) is expected


class _Stream:
    def __init__(self, *, tty: bool) -> None:
        self.tty = tty

    def isatty(self) -> bool:
        return self.tty


def colour_formatter(monkeypatch: pytest.MonkeyPatch) -> logging.Formatter:
    """Configure a coloured docker handler and return its formatter."""
    monkeypatch.setattr("quickticket.logging.is_docker", lambda: True)
    monkeypatch.setattr("quickticket.logging.stream_supports_colour", lambda _: True)
    setup_logging(verbosity=LogVerbosity.MINIMAL)
    formatter = logging.getLogger().handlers[-1].formatter
    assert formatter is not None
    return formatter


@pytest.mark.parametrize(
    ("level", "colour"),
    [
        (logging.DEBUG, "\x1b[40;1m"),
        (logging.INFO, "\x1b[34;1m"),
        (logging.WARNING, "\x1b[33;1m"),
        (logging.ERROR, "\x1b[31m"),
        (logging.CRITICAL, "\x1b[41m"),
    ],
)
def test_colour_formatter_colours_each_level(
    level: int,
    colour: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = logging.LogRecord("quickticket", level, __file__, 1, "hello", None, None)

    output = colour_formatter(monkeypatch).format(record)

    assert colour in output
    assert record.levelname in output
    assert "hello" in output


def test_colour_formatter_falls_back_to_debug_colour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = logging.LogRecord("quickticket", 5, __file__, 1, "hello", None, None)

    output = colour_formatter(monkeypatch).format(record)

    assert "\x1b[40;1m" in output


def _raise_boom() -> None:
    raise RuntimeError("boom")


def test_colour_formatter_prints_tracebacks_in_red(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    try:
        _raise_boom()
    except RuntimeError:
        exc_info = sys.exc_info()

    record = logging.LogRecord("quickticket", logging.ERROR, __file__, 1, "failed", None, exc_info)

    output = colour_formatter(monkeypatch).format(record)

    assert "\x1b[31m" in output
    assert "RuntimeError: boom" in output
    assert record.exc_text is None


def test_is_docker_detects_dockerenv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "exists", lambda self: True)

    assert is_docker() is True


def test_is_docker_detects_cgroup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "exists", lambda self: False)
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Path, "open", lambda self: io.StringIO("0::/docker/abc\n"))

    assert is_docker() is True


def test_is_docker_false_without_markers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "exists", lambda self: False)
    monkeypatch.setattr(Path, "is_file", lambda self: False)

    assert is_docker() is False
