"""Fixture supplying an in-memory object store for the app."""

import pytest
from obstore.store import MemoryStore

from quickticket.dependencies.store import Store

__all__ = ("store",)


@pytest.fixture
def store() -> Store:
    return MemoryStore()
