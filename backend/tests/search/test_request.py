"""Tests for the seam every Meilisearch request goes through.

The seam classifies the SDK's failures, retries the transient ones until a
deadline, waits for the tasks a call enqueues, and translates what is left, so
these tests drive it with a fake transport and observe what it sends and what
it raises.

"""

import httpx2
import pytest

from quickticket.search import (
    DEFAULT_SEARCH_KEY_SPEC,
    EVENTS_INDEX_UID,
    NO_RETRY,
    SEARCH_KEY_UID,
    RetryPolicy,
    SearchError,
    SearchKeyError,
)
from tests.search.helpers import RETRY, existing_key, make_request, task_response

EXHAUSTED = RetryPolicy(deadline=0.05, interval=0.1)
"""A policy that runs out after a second attempt without looping for a second."""


async def test_attempt_retries_server_errors() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx2.Response(503, json={"code": "unavailable"})
        return httpx2.Response(200, json=existing_key())

    async with make_request(httpx2.MockTransport(handler), retry=RETRY) as request:
        key = await request.attempt(
            "get API key",
            lambda: request.client.get_key(SEARCH_KEY_UID),
            error=SearchKeyError,
        )

    assert key is not None
    assert key.key == "search-key"
    assert attempts == 2


async def test_attempt_retries_rate_limits() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx2.Response(429, json={"code": "too_many_requests"})
        return httpx2.Response(200, json=existing_key())

    async with make_request(httpx2.MockTransport(handler), retry=RETRY) as request:
        await request.attempt("get API key", lambda: request.client.get_key(SEARCH_KEY_UID))

    assert attempts == 2


async def test_attempt_retries_transport_errors() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx2.ConnectError("Connection refused", request=request)
        return httpx2.Response(200, json=existing_key())

    async with make_request(httpx2.MockTransport(handler), retry=RETRY) as request:
        await request.attempt("get API key", lambda: request.client.get_key(SEARCH_KEY_UID))

    assert attempts == 2


async def test_attempt_rejects_a_permanent_failure() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        return httpx2.Response(400, json={"code": "invalid_api_key"})

    async with make_request(httpx2.MockTransport(handler), retry=RETRY) as request:
        with pytest.raises(SearchError, match="Failed to get API key"):
            await request.attempt("get API key", lambda: request.client.get_key(SEARCH_KEY_UID))

    assert attempts == 1


async def test_attempt_reports_the_failure_that_outlasted_the_deadline() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, json={"code": "internal"})

    async with make_request(httpx2.MockTransport(handler), retry=EXHAUSTED) as request:
        with pytest.raises(SearchError, match=r"Failed to get API key.*after 2 attempts"):
            await request.attempt("get API key", lambda: request.client.get_key(SEARCH_KEY_UID))


async def test_attempt_without_retry_sends_one_request() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(500, json={"code": "internal"})

    async with make_request(httpx2.MockTransport(handler), retry=NO_RETRY) as request:
        with pytest.raises(SearchError, match="Failed to get API key"):
            await request.attempt("get API key", lambda: request.client.get_key(SEARCH_KEY_UID))

    assert len(requests) == 1


async def test_attempt_returns_none_for_a_missing_entity() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"code": "api_key_not_found"})

    async with make_request(httpx2.MockTransport(handler)) as request:
        key = await request.attempt(
            "get API key",
            lambda: request.client.get_key(SEARCH_KEY_UID),
            missing_ok=True,
        )

    assert key is None


async def test_attempt_raises_for_a_missing_entity() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"code": "api_key_not_found"})

    async with make_request(httpx2.MockTransport(handler)) as request:
        with pytest.raises(SearchError, match="Failed to get API key"):
            await request.attempt("get API key", lambda: request.client.get_key(SEARCH_KEY_UID))


async def test_attempt_returns_none_for_a_conflicting_creation() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(409, json={"code": "api_key_already_exists"})

    async with make_request(httpx2.MockTransport(handler), retry=RETRY) as request:
        key = await request.attempt(
            "create API key",
            lambda: request.client.create_key(DEFAULT_SEARCH_KEY_SPEC.to_create()),
            conflict_ok=True,
        )

    assert key is None
    assert len(requests) == 1


async def test_attempt_rejects_an_unexpected_conflict() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(409, json={"code": "api_key_already_exists"})

    async with make_request(httpx2.MockTransport(handler), retry=RETRY) as request:
        with pytest.raises(SearchError, match="Failed to create API key"):
            await request.attempt(
                "create API key",
                lambda: request.client.create_key(DEFAULT_SEARCH_KEY_SPEC.to_create()),
            )

    assert len(requests) == 1


async def test_attempt_rejects_a_master_key_problem() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={"message": "The provided API key is invalid."})

    async with make_request(httpx2.MockTransport(handler), retry=RETRY) as request:
        with pytest.raises(SearchError, match="master API key"):
            await request.attempt("get API key", lambda: request.client.get_key(SEARCH_KEY_UID))


async def test_attempt_rejects_a_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"uid": SEARCH_KEY_UID})

    async with make_request(httpx2.MockTransport(handler)) as request:
        with pytest.raises(SearchError, match="Invalid response"):
            await request.attempt("get API key", lambda: request.client.get_key(SEARCH_KEY_UID))


async def test_submit_waits_for_the_enqueued_task() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "POST" and request.url.path.endswith("/documents"):
            return httpx2.Response(202, json=task_response(7, "documentAdditionOrUpdate"))
        if request.method == "GET" and request.url.path == "/tasks/7":
            return httpx2.Response(200, json=task_response(7, "documentAdditionOrUpdate"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_request(httpx2.MockTransport(handler)) as request:
        await request.submit(
            "index event documents",
            lambda: request.client.index(EVENTS_INDEX_UID).add_documents([{"id": "event-1"}]),
        )

    assert [(request.method, request.url.path) for request in requests] == [
        ("POST", f"/indexes/{EVENTS_INDEX_UID}/documents"),
        ("GET", "/tasks/7"),
    ]


async def test_submit_retries_a_failed_wait() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "POST" and request.url.path.endswith("/documents"):
            return httpx2.Response(202, json=task_response(7, "documentAdditionOrUpdate"))
        if request.method == "GET" and request.url.path == "/tasks/7":
            if len(requests) == 2:
                return httpx2.Response(503, json={"code": "unavailable"})
            return httpx2.Response(200, json=task_response(7, "documentAdditionOrUpdate"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_request(httpx2.MockTransport(handler), retry=RETRY) as request:
        await request.submit(
            "index event documents",
            lambda: request.client.index(EVENTS_INDEX_UID).add_documents([{"id": "event-1"}]),
        )

    assert len(requests) == 3


async def test_submit_reports_a_failed_task() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST" and request.url.path.endswith("/documents"):
            return httpx2.Response(202, json=task_response(3, "documentAdditionOrUpdate"))
        if request.method == "GET" and request.url.path == "/tasks/3":
            return httpx2.Response(
                200,
                json={
                    **task_response(3, "documentAdditionOrUpdate"),
                    "status": "failed",
                    "error": {
                        "message": "Invalid document",
                        "code": "invalid_document",
                        "type": "invalid_request",
                        "link": "https://www.meilisearch.com/docs",
                    },
                },
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_request(httpx2.MockTransport(handler)) as request:
        with pytest.raises(SearchError, match="Failed to index event documents: Invalid document"):
            await request.submit(
                "index event documents",
                lambda: request.client.index(EVENTS_INDEX_UID).add_documents([{"id": "event-1"}]),
            )


async def test_submit_reports_a_canceled_task() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST" and request.url.path.endswith("/documents"):
            return httpx2.Response(202, json=task_response(3, "documentAdditionOrUpdate"))
        if request.method == "GET" and request.url.path == "/tasks/3":
            return httpx2.Response(
                200,
                json={**task_response(3, "documentAdditionOrUpdate"), "status": "canceled"},
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_request(httpx2.MockTransport(handler)) as request:
        with pytest.raises(SearchError, match="canceled"):
            await request.submit(
                "index event documents",
                lambda: request.client.index(EVENTS_INDEX_UID).add_documents([{"id": "event-1"}]),
            )
