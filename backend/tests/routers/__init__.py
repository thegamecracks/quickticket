"""HTTP-level tests for the QuickTicket API.

These tests drive the real app through ``httpx`` and assert status codes,
payloads, authorization, cookies, and pagination at the HTTP seam. Provider
network calls are faked at the boundary, while :mod:`tests.fixtures` supplies
the seeded dataset and an authentication override for tests that do not
exercise the login flow.

"""
