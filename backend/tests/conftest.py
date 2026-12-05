"""Shared fixtures and helpers for the test suite."""

pytest_plugins = [
    "tests.fixtures.app",
    "tests.fixtures.auth",
    "tests.fixtures.cache",
    "tests.fixtures.dataset",
    "tests.fixtures.db",
    "tests.fixtures.http",
    "tests.fixtures.images",
    "tests.fixtures.payments",
    "tests.fixtures.search",
    "tests.fixtures.store",
    "tests.fixtures.tasks",
    "tests.fixtures.time",
]
