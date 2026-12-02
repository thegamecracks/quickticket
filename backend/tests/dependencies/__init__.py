"""Tests for the dependency layer.

These tests cover the request-scoped services and long-lived backends that
dependencies construct: database sessions, caching, rate limiting, cookie
sessions, image processing and storage, email senders, and task-queue wiring.
They observe each dependency's public result or the behavior it enables rather
than reaching into its internals.

"""
