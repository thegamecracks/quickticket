"""Fixtures for freezing and formatting time in tests."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from datetime import datetime

import pytest
import time_machine
from time_machine import Traveller

__all__ = (
    "MakeTraveller",
    "isoformat",
)

MakeTraveller = Callable[[datetime], Traveller]
"""Freeze the clock at the given instant and return the new traveller."""


@pytest.fixture
def make_traveller() -> Iterator[MakeTraveller]:
    """Return a factory that freezes the clock at a given instant.

    The clock does not tick, so advance it by shifting the traveller the test
    already holds rather than freezing again. Every traveller is stopped when
    the test ends, keeping the wall clock out of other tests.

    :param at: The timezone-aware instant to freeze the clock at.
    :returns: A traveller frozen at ``at``, stopped after the test.
    """
    with ExitStack() as stack:

        def make(at: datetime) -> Traveller:
            return stack.enter_context(time_machine.travel(at, tick=False))

        yield make


def isoformat(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")
