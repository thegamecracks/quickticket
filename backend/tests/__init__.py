"""Test suite for the QuickTicket backend.

Tests mirror the ``quickticket`` package layout and assert behavior at public
seams such as HTTP routes and service methods, rather than private helpers.
Shared fixtures live in :mod:`tests.fixtures`, grouped by purpose, and
:mod:`tests.dataset` provides the seeded domain objects from which expected
payloads are built.

"""
