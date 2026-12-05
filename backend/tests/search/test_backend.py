"""Tests for the Meilisearch adapter under the search seam.

The adapter is the only module that knows the SDK's names, routes, and models,
so these tests fake the SDK's HTTP transport to cover each operation's request
and the outcomes it maps to values.

"""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from unittest import mock

import httpx2
import pytest

from quickticket.search import (
    DEFAULT_SEARCH_KEY_SPEC,
    EVENTS_INDEX_SPEC,
    EVENTS_INDEX_UID,
    SEARCH_KEY_UID,
    DocumentPage,
    TaskStatus,
)
from quickticket.search._backends import (
    MeilisearchBackend,
    SearchInvalidResponse,
    SearchRejected,
    SearchUnavailable,
)
from tests.fixtures.search import search_transport_factory
from tests.search.helpers import SEARCH_SETTINGS, existing_key, index_response, task_response


@asynccontextmanager
async def make_backend(transport: httpx2.MockTransport) -> AsyncGenerator[MeilisearchBackend]:
    """Yield the SDK adapter, with the SDK talking to the mocked transport."""
    with mock.patch(
        "meilisearch_python_sdk._client._async_client.HttpxAsyncClient",
        search_transport_factory(transport),
    ):
        async with MeilisearchBackend(SEARCH_SETTINGS) as backend:
            yield backend


async def test_get_key_reads_and_authenticates() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json=existing_key())

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        key = await backend.get_key(SEARCH_KEY_UID)

    assert key is not None
    assert key.value == "search-key"
    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/keys/{SEARCH_KEY_UID}"),
    ]
    assert requests[0].headers["Authorization"] == "Bearer SearchMasterAPIKey"


async def test_get_key_returns_none_when_missing() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"code": "api_key_not_found"})

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        assert await backend.get_key(SEARCH_KEY_UID) is None


async def test_get_key_raises_for_an_unexpected_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json={"code": "invalid_api_key"})

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        with pytest.raises(SearchRejected) as failed:
            await backend.get_key(SEARCH_KEY_UID)

    assert failed.value.status == 400


async def test_create_key_creates_the_specified_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(201, json=existing_key())

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        created = await backend.create_key(DEFAULT_SEARCH_KEY_SPEC)

    assert created is True
    assert [request.method for request in requests] == ["POST"]
    assert json.loads(requests[0].content) == {
        "uid": SEARCH_KEY_UID,
        "name": "QuickTicket search key",
        "description": "QuickTicket search-only key",
        "actions": ["search"],
        "indexes": ["events", "venues", "organizations"],
        "expiresAt": None,
    }


async def test_create_key_returns_false_for_a_concurrent_creation() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(409, json={"code": "api_key_already_exists"})

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        assert await backend.create_key(DEFAULT_SEARCH_KEY_SPEC) is False


async def test_create_key_raises_for_an_unexpected_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json={"code": "invalid_api_key"})

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        with pytest.raises(SearchRejected) as failed:
            await backend.create_key(DEFAULT_SEARCH_KEY_SPEC)

    assert failed.value.status == 400


async def test_update_key_patches_the_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json=existing_key())

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        await backend.update_key(
            SEARCH_KEY_UID,
            name="New name",
            description="New description",
        )

    assert [(request.method, request.url.path) for request in requests] == [
        ("PATCH", f"/keys/{SEARCH_KEY_UID}"),
    ]
    assert json.loads(requests[0].content) == {
        "name": "New name",
        "description": "New description",
    }


async def test_delete_key_returns_none_when_missing() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"code": "api_key_not_found"})

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        await backend.delete_key(SEARCH_KEY_UID)


async def test_get_index_reads_the_index() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=index_response())

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        index = await backend.get_index(EVENTS_INDEX_UID)

    assert index is not None
    assert (index.uid, index.primary_key) == (EVENTS_INDEX_UID, "id")


async def test_get_index_returns_none_when_missing() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"code": "index_not_found"})

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        assert await backend.get_index(EVENTS_INDEX_UID) is None


async def test_create_index_creates_and_returns_true() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "POST" and request.url.path == "/indexes":
            return httpx2.Response(202, json={"taskUid": 0})
        if request.method == "GET" and request.url.path == "/tasks/0":
            return httpx2.Response(200, json=task_response(0, "indexCreation"))
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        created = await backend.create_index(
            EVENTS_INDEX_UID,
            EVENTS_INDEX_SPEC.primary_key,
            timeout=1,
        )

    assert created is True
    assert json.loads(requests[0].content) == {
        "uid": EVENTS_INDEX_UID,
        "primaryKey": EVENTS_INDEX_SPEC.primary_key,
    }


async def test_create_index_returns_false_for_a_concurrent_creation() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(409, json={"code": "index_already_exists"})

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        created = await backend.create_index(
            EVENTS_INDEX_UID,
            EVENTS_INDEX_SPEC.primary_key,
            timeout=1,
        )

    assert created is False


async def test_create_index_times_out_while_waiting_for_its_task() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST" and request.url.path == "/indexes":
            return httpx2.Response(202, json={"taskUid": 0})
        if request.method == "GET" and request.url.path == "/tasks/0":
            return httpx2.Response(200, json=task_response(0, "indexCreation", status="enqueued"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        with pytest.raises(SearchUnavailable):
            await backend.create_index(
                EVENTS_INDEX_UID,
                EVENTS_INDEX_SPEC.primary_key,
                timeout=0.01,
            )


async def test_update_settings_returns_the_task_uid() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if (
            request.method == "PATCH"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/settings"
        ):
            return httpx2.Response(202, json=task_response(4, "settingsUpdate"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        task_uid = await backend.update_settings(EVENTS_INDEX_UID, EVENTS_INDEX_SPEC.settings)

    assert task_uid == 4


async def test_add_documents_returns_the_task_uid() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(202, json=task_response(7, "documentAdditionOrUpdate"))

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        task_uid = await backend.add_documents(EVENTS_INDEX_UID, [{"id": "event-1"}])

    assert task_uid == 7
    assert json.loads(requests[0].content) == [{"id": "event-1"}]


async def test_delete_document_returns_none_when_missing() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"code": "document_not_found"})

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        assert await backend.delete_document(EVENTS_INDEX_UID, "event-1") is None


async def test_delete_documents_returns_the_task_uid() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(202, json=task_response(9, "documentDeletion"))

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        task_uid = await backend.delete_documents(EVENTS_INDEX_UID, ["event-1", "event-2"])

    assert task_uid == 9
    assert json.loads(requests[0].content) == ["event-1", "event-2"]


async def test_get_document_ids_reads_the_primary_key() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        offset = int(request.url.params["offset"])
        limit = int(request.url.params["limit"])
        return httpx2.Response(
            200,
            json={
                "results": [{"id": "event-1"}, {"id": "event-2"}][offset : offset + limit],
                "offset": offset,
                "limit": limit,
                "total": 3,
            },
        )

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        page = await backend.get_document_ids(
            EVENTS_INDEX_UID,
            primary_key="id",
            offset=0,
            limit=2,
        )

    assert page == DocumentPage(ids=["event-1", "event-2"], total=3)


async def test_wait_for_task_reports_success() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=task_response(7, "documentAdditionOrUpdate"))

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        status = await backend.wait_for_task(7, timeout=1)

    assert status == TaskStatus("succeeded")


async def test_wait_for_task_reports_a_failed_task() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                **task_response(7, "documentAdditionOrUpdate"),
                "status": "failed",
                "error": {
                    "message": "Invalid document",
                    "code": "invalid_document",
                    "type": "invalid_request",
                    "link": "https://www.meilisearch.com/docs",
                },
            },
        )

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        status = await backend.wait_for_task(7, timeout=1)

    assert status == TaskStatus("failed", "Invalid document")


async def test_wait_for_task_reports_a_canceled_task() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={**task_response(7, "documentAdditionOrUpdate"), "status": "canceled"},
        )

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        status = await backend.wait_for_task(7, timeout=1)

    assert status == TaskStatus("canceled")


async def test_transport_errors_become_unavailable() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused", request=request)

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        with pytest.raises(SearchUnavailable):
            await backend.get_key(SEARCH_KEY_UID)


async def test_malformed_responses_become_invalid() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"uid": SEARCH_KEY_UID})

    async with make_backend(httpx2.MockTransport(handler)) as backend:
        with pytest.raises(SearchInvalidResponse):
            await backend.get_key(SEARCH_KEY_UID)
