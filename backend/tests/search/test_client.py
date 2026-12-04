"""Tests for the search client, its provisioning specs, and reindexing.

:class:`SearchClient` wraps the Meilisearch SDK, so these tests fake the SDK's
HTTP transport to cover key and index provisioning, retries, error translation,
key fetches, document writes, and rebuilding the events index.

"""

import json
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from unittest import mock

import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.search import (
    EVENTS_INDEX_SPEC,
    EVENTS_INDEX_UID,
    SEARCH_KEY_DESCRIPTION,
    SEARCH_KEY_NAME,
    SEARCH_KEY_UID,
    EventDocument,
    SearchClient,
    SearchError,
    SearchIndexError,
    SearchKeyError,
    SearchKeySpec,
    load_event_for_document,
    reindex_events,
)
from quickticket.settings import SearchSettings
from tests.conftest import DatasetLoader, search_transport_factory

SEARCH_SETTINGS = SearchSettings(
    url="http://search:7700/",
    public_url="http://127.0.0.1:7700",
    master_api_key="SearchMasterAPIKey",
)
"""The settings every search client in this module connects with."""


@asynccontextmanager
async def make_client(
    transport: httpx2.MockTransport,
) -> AsyncGenerator[SearchClient]:
    """Yield a search client whose SDK talks to the mocked transport."""
    with mock.patch(
        "meilisearch_python_sdk._client._async_client.HttpxAsyncClient",
        search_transport_factory(transport),
    ):
        async with SearchClient.from_settings(SEARCH_SETTINGS) as client:
            yield client


def existing_key(**overrides: object) -> dict[str, object]:
    key: dict[str, object] = {
        "uid": SEARCH_KEY_UID,
        "key": "search-key",
        "name": SEARCH_KEY_NAME,
        "description": SEARCH_KEY_DESCRIPTION,
        "actions": ["search"],
        "indexes": ["events", "venues", "organizations"],
        "expiresAt": None,
        "createdAt": "2024-01-01T00:00:00Z",
        "updatedAt": "2024-01-01T00:00:00Z",
    }
    key.update(overrides)
    return key


async def test_provision_search_key_creates_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(404, json={"code": "api_key_not_found"})
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(201, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_key(retry_timeout=0)

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/keys/{SEARCH_KEY_UID}"),
        ("POST", "/keys"),
    ]
    assert json.loads(requests[-1].content) == {
        "uid": SEARCH_KEY_UID,
        "name": SEARCH_KEY_NAME,
        "description": SEARCH_KEY_DESCRIPTION,
        "actions": ["search"],
        "indexes": ["events", "venues", "organizations"],
        "expiresAt": None,
    }


async def test_provision_search_key_uses_spec() -> None:
    spec = SearchKeySpec(
        uid="11111111-1111-4111-8111-111111111111",
        name="Custom key",
        description="Custom description",
        actions=("search",),
        indexes=("events",),
    )
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/keys/{spec.uid}":
            return httpx2.Response(404, json={"code": "api_key_not_found"})
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(
                201,
                json=existing_key(
                    uid=spec.uid,
                    name=spec.name,
                    description=spec.description,
                    actions=list(spec.actions),
                    indexes=list(spec.indexes),
                ),
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_key(spec=spec, retry_timeout=0)

    assert json.loads(requests[-1].content) == {
        "uid": spec.uid,
        "name": spec.name,
        "description": spec.description,
        "actions": list(spec.actions),
        "indexes": list(spec.indexes),
        "expiresAt": None,
    }


async def test_provision_search_key_leaves_matching_key_alone() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_key(retry_timeout=0)

    assert [request.method for request in requests] == ["GET"]


async def test_provision_search_key_updates_metadata_in_place() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(
                200,
                json=existing_key(name="Old name", description="Old description"),
            )
        if request.method == "PATCH" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_key(retry_timeout=0)

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/keys/{SEARCH_KEY_UID}"),
        ("PATCH", f"/keys/{SEARCH_KEY_UID}"),
    ]
    assert json.loads(requests[-1].content) == {
        "name": SEARCH_KEY_NAME,
        "description": SEARCH_KEY_DESCRIPTION,
    }


async def test_provision_search_key_replaces_key_with_other_permissions() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(
                200,
                json=existing_key(actions=["search", "documents.add"]),
            )
        if request.method == "DELETE" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(204)
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(201, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_key(retry_timeout=0)

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/keys/{SEARCH_KEY_UID}"),
        ("DELETE", f"/keys/{SEARCH_KEY_UID}"),
        ("POST", "/keys"),
    ]


async def test_provision_search_key_ignores_permission_order() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(
                200,
                json=existing_key(indexes=["venues", "organizations", "events"]),
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_key(retry_timeout=0)


async def test_provision_search_key_rejects_invalid_master_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(401, json={"message": "The provided API key is invalid."})

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchKeyError, match="master API key"):
            await client.provision_key(retry_timeout=0)

    assert len(requests) == 1


async def test_provision_search_key_retries_connection_errors() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1

        if attempts == 1:
            raise httpx2.ConnectError("Connection refused", request=request)
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_key(retry_timeout=1, retry_interval=0)

    assert attempts == 2


async def test_provision_search_key_retries_concurrent_creation() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1

        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            if attempts == 1:
                return httpx2.Response(404, json={"code": "api_key_not_found"})
            return httpx2.Response(200, json=existing_key())
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(409, json={"code": "api_key_already_exists"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_key(retry_timeout=1, retry_interval=0)

    assert attempts == 3


async def test_provision_search_key_retries_server_errors() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1

        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            if attempts == 1:
                return httpx2.Response(503, json={"code": "unavailable"})
            return httpx2.Response(200, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_key(retry_timeout=1, retry_interval=0)

    assert attempts == 2


async def test_provision_search_key_reports_update_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json=existing_key(name="Old name"))
        if request.method == "PATCH" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(400, json={"code": "invalid_api_key_name"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchKeyError, match="Failed to update API key"):
            await client.provision_key(retry_timeout=0)


async def test_provision_search_key_times_out() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused", request=request)

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchKeyError, match="Timed out"):
            await client.provision_key(retry_timeout=0)


async def test_fetch_search_key_rejects_invalid_master_key() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={"code": "invalid_api_key"})

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchKeyError, match="master API key"):
            await client.fetch_key()


async def test_fetch_search_key_reports_server_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, json={"code": "internal"})

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchKeyError, match="Failed to get API key"):
            await client.fetch_key()


async def test_fetch_search_key_rejects_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"uid": SEARCH_KEY_UID})

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchKeyError, match="Invalid response"):
            await client.fetch_key()


async def test_provision_search_key_rejects_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json={"uid": SEARCH_KEY_UID})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchKeyError, match="Invalid response"):
            await client.provision_key(retry_timeout=0)


def index_response(**overrides: object) -> dict[str, object]:
    index: dict[str, object] = {
        "uid": EVENTS_INDEX_UID,
        "primaryKey": "id",
        "createdAt": "2024-01-01T00:00:00Z",
        "updatedAt": "2024-01-01T00:00:00Z",
    }
    index.update(overrides)
    return index


def task_response(uid: int, task_type: str) -> dict[str, object]:
    """Build a response the SDK parses as both a TaskInfo and a TaskResult."""
    return {
        "taskUid": uid,
        "uid": uid,
        "indexUid": EVENTS_INDEX_UID,
        "status": "succeeded",
        "type": task_type,
        "enqueuedAt": "2024-01-01T00:00:00Z",
    }


async def test_provision_search_indexes_creates_index_and_applies_settings() -> None:
    requests: list[httpx2.Request] = []
    created = False

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal created
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            if not created:
                return httpx2.Response(404, json={"code": "index_not_found"})
            return httpx2.Response(200, json=index_response())
        if request.method == "POST" and request.url.path == "/indexes":
            created = True
            return httpx2.Response(202, json={"taskUid": 0})
        if request.method == "GET" and request.url.path == "/tasks/0":
            return httpx2.Response(200, json=task_response(0, "indexCreation"))
        if (
            request.method == "PATCH"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/settings"
        ):
            return httpx2.Response(202, json=task_response(1, "settingsUpdate"))
        if request.method == "GET" and request.url.path == "/tasks/1":
            return httpx2.Response(200, json=task_response(1, "settingsUpdate"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_indexes(retry_timeout=0)

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("POST", "/indexes"),
        ("GET", "/tasks/0"),
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("PATCH", f"/indexes/{EVENTS_INDEX_UID}/settings"),
        ("GET", "/tasks/1"),
    ]
    assert json.loads(requests[1].content) == {
        "uid": EVENTS_INDEX_UID,
        "primaryKey": "id",
    }
    assert json.loads(requests[4].content) == EVENTS_INDEX_SPEC.settings.model_dump(
        by_alias=True,
        exclude_none=True,
    )


async def test_provision_search_indexes_applies_settings_to_existing_index() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response())
        if (
            request.method == "PATCH"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/settings"
        ):
            return httpx2.Response(202, json=task_response(0, "settingsUpdate"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_indexes(retry_timeout=0)

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("PATCH", f"/indexes/{EVENTS_INDEX_UID}/settings"),
    ]


async def test_provision_search_indexes_rejects_mismatched_primary_key() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response(primaryKey="uuid"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchIndexError, match="primary key"):
            await client.provision_indexes(retry_timeout=0)


async def test_provision_search_indexes_retries_concurrent_creation() -> None:
    requests: list[httpx2.Request] = []
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            attempts += 1
            if attempts == 1:
                return httpx2.Response(404, json={"code": "index_not_found"})
            return httpx2.Response(200, json=index_response())
        if request.method == "POST" and request.url.path == "/indexes":
            return httpx2.Response(409, json={"code": "index_already_exists"})
        if (
            request.method == "PATCH"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/settings"
        ):
            return httpx2.Response(202, json=task_response(0, "settingsUpdate"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.provision_indexes(retry_timeout=1, retry_interval=0)

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("POST", "/indexes"),
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("PATCH", f"/indexes/{EVENTS_INDEX_UID}/settings"),
    ]


async def test_provision_search_indexes_rejects_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json={"uid": EVENTS_INDEX_UID})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchIndexError, match="Invalid response"):
            await client.provision_indexes(retry_timeout=0)


async def test_provision_search_indexes_rejects_mismatched_uid() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(
                200,
                json=index_response(uid="11111111-1111-4111-8111-111111111111"),
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchIndexError, match="expected"):
            await client.provision_indexes(retry_timeout=0)


async def test_provision_search_indexes_reports_settings_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response())
        if (
            request.method == "PATCH"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/settings"
        ):
            return httpx2.Response(400, json={"code": "invalid_index_settings"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchIndexError, match="Failed to update index settings"):
            await client.provision_indexes(retry_timeout=0)


async def test_add_event_documents_indexes_batch_and_waits() -> None:
    requests: list[httpx2.Request] = []
    documents = [{"id": "event-1"}, {"id": "event-2"}]

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if (
            request.method == "POST"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/documents"
        ):
            return httpx2.Response(202, json=task_response(7, "documentAdditionOrUpdate"))
        if request.method == "GET" and request.url.path == "/tasks/7":
            return httpx2.Response(200, json=task_response(7, "documentAdditionOrUpdate"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        await client.add_event_documents(documents)

    assert [(request.method, request.url.path) for request in requests] == [
        ("POST", f"/indexes/{EVENTS_INDEX_UID}/documents"),
        ("GET", "/tasks/7"),
    ]
    assert json.loads(requests[0].content) == documents


async def test_add_event_documents_reports_failed_task() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if (
            request.method == "POST"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/documents"
        ):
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

    async with make_client(httpx2.MockTransport(handler)) as client:
        with pytest.raises(SearchError, match="Invalid document"):
            await client.add_event_documents([{"id": "event-1"}])


async def test_prune_event_documents_deletes_only_orphans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("quickticket.search.client.DOCUMENT_BATCH_SIZE", 2)
    documents = [{"id": "keep-1"}, {"id": "stale-1"}, {"id": "keep-2"}]
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/documents":
            offset = int(request.url.params["offset"])
            limit = int(request.url.params["limit"])
            return httpx2.Response(
                200,
                json={
                    "results": documents[offset : offset + limit],
                    "offset": offset,
                    "limit": limit,
                    "total": len(documents),
                },
            )
        if (
            request.method == "POST"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/documents/delete-batch"
        ):
            return httpx2.Response(202, json=task_response(9, "documentDeletion"))
        if request.method == "GET" and request.url.path == "/tasks/9":
            return httpx2.Response(200, json=task_response(9, "documentDeletion"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_client(httpx2.MockTransport(handler)) as client:
        removed = await client.prune_event_documents({"keep-1", "keep-2"})

    assert removed == 1
    assert [
        request.url.params["offset"]
        for request in requests
        if request.url.path.endswith(f"/{EVENTS_INDEX_UID}/documents")
    ] == ["0", "2"]
    [deletion] = [
        request
        for request in requests
        if request.method == "POST" and request.url.path.endswith("/delete-batch")
    ]
    assert json.loads(deletion.content) == ["stale-1"]


async def test_reindex_events_rebuilds_index_from_database(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="quickticket.search")
    monkeypatch.setattr("quickticket.search.reindex.REINDEX_BATCH_SIZE", 2)
    await dataset_loader.load()
    events = sorted(dataset_loader.dataset.events, key=lambda event: event.id)
    async with make_session.begin() as session:
        expected_documents: list[dict[str, Any]] = []
        for event in events:
            loaded = await load_event_for_document(session, event.id)
            assert loaded is not None
            expected_documents.append(EventDocument.from_event(loaded).to_index_document())

    stale_id = "00000000-0000-0000-0000-000000000000"
    index_ids = [*[document["id"] for document in expected_documents], stale_id]
    uploaded: list[dict[str, Any]] = []
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response())
        if (
            request.method == "POST"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/documents"
        ):
            uploaded.extend(json.loads(request.content))
            return httpx2.Response(202, json=task_response(1, "documentAdditionOrUpdate"))
        if request.method == "GET" and request.url.path == "/tasks/1":
            return httpx2.Response(200, json=task_response(1, "documentAdditionOrUpdate"))
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/documents":
            offset = int(request.url.params["offset"])
            limit = int(request.url.params["limit"])
            return httpx2.Response(
                200,
                json={
                    "results": [
                        {"id": index_id} for index_id in index_ids[offset : offset + limit]
                    ],
                    "offset": offset,
                    "limit": limit,
                    "total": len(index_ids),
                },
            )
        if (
            request.method == "POST"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/documents/delete-batch"
        ):
            return httpx2.Response(202, json=task_response(2, "documentDeletion"))
        if request.method == "GET" and request.url.path == "/tasks/2":
            return httpx2.Response(200, json=task_response(2, "documentDeletion"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with (
        make_client(httpx2.MockTransport(handler)) as client,
        make_session.begin() as session,
    ):
        await reindex_events(session, client)

    assert uploaded == expected_documents
    batches = [
        json.loads(request.content)
        for request in requests
        if request.method == "POST" and request.url.path.endswith(f"/{EVENTS_INDEX_UID}/documents")
    ]
    assert all(len(batch) <= 2 for batch in batches)
    assert len(batches) > 1
    [deletion] = [
        request
        for request in requests
        if request.method == "POST" and request.url.path.endswith("/delete-batch")
    ]
    assert json.loads(deletion.content) == [stale_id]
    assert "Indexed 2 events (2 total)" in caplog.text
    assert f"Reindexed {len(events)} events, removed 1 stale documents" in caplog.text
