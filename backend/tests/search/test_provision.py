"""Tests for reconciling the search-only key and the search indexes.

:class:`SearchProvisioner` runs over the Meilisearch request seam, so these
tests fake the SDK's HTTP transport to cover each reconcile branch, the retries
the seam performs, and the errors the CLI reports.

"""

import json

import httpx2
import pytest

from quickticket.search import (
    EVENTS_INDEX_SPEC,
    EVENTS_INDEX_UID,
    SEARCH_KEY_DESCRIPTION,
    SEARCH_KEY_NAME,
    SEARCH_KEY_UID,
    SearchIndexError,
    SearchKeyError,
    SearchKeySpec,
)
from tests.search.helpers import (
    RETRY,
    existing_key,
    index_response,
    make_provisioner,
    make_request,
    task_response,
)


async def test_provision_search_key_creates_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(404, json={"code": "api_key_not_found"})
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(201, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        await provisioner.key()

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

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        await provisioner.key(spec=spec)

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

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        await provisioner.key()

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

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        await provisioner.key()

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

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        await provisioner.key()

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

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        await provisioner.key()


async def test_provision_search_key_rejects_invalid_master_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(401, json={"message": "The provided API key is invalid."})

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        with pytest.raises(SearchKeyError, match="master API key"):
            await provisioner.key()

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

    async with make_provisioner(httpx2.MockTransport(handler), retry=RETRY) as provisioner:
        await provisioner.key()

    assert attempts == 2


async def test_provision_search_key_adopts_a_concurrent_creation() -> None:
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

    async with make_provisioner(httpx2.MockTransport(handler), retry=RETRY) as provisioner:
        await provisioner.key()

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

    async with make_provisioner(httpx2.MockTransport(handler), retry=RETRY) as provisioner:
        await provisioner.key()

    assert attempts == 2


async def test_provision_search_key_reports_update_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json=existing_key(name="Old name"))
        if request.method == "PATCH" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(400, json={"code": "invalid_api_key_name"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        with pytest.raises(SearchKeyError, match="Failed to update API key"):
            await provisioner.key()


async def test_provision_search_key_times_out() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused", request=request)

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        with pytest.raises(SearchKeyError, match="Failed to get API key"):
            await provisioner.key()


async def test_read_search_key_rejects_invalid_master_key() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={"code": "invalid_api_key"})

    async with make_request(httpx2.MockTransport(handler)) as request:
        with pytest.raises(SearchKeyError, match="master API key"):
            await request.read_key(SEARCH_KEY_UID)


async def test_read_search_key_reports_server_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, json={"code": "internal"})

    async with make_request(httpx2.MockTransport(handler)) as request:
        with pytest.raises(SearchKeyError, match="Failed to get API key"):
            await request.read_key(SEARCH_KEY_UID)


async def test_read_search_key_rejects_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"uid": SEARCH_KEY_UID})

    async with make_request(httpx2.MockTransport(handler)) as request:
        with pytest.raises(SearchKeyError, match="Invalid response"):
            await request.read_key(SEARCH_KEY_UID)


async def test_provision_search_key_rejects_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json={"uid": SEARCH_KEY_UID})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        with pytest.raises(SearchKeyError, match="Invalid response"):
            await provisioner.key()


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

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        await provisioner.indexes()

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
        if request.method == "GET" and request.url.path == "/tasks/0":
            return httpx2.Response(200, json=task_response(0, "settingsUpdate"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        await provisioner.indexes()

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("PATCH", f"/indexes/{EVENTS_INDEX_UID}/settings"),
        ("GET", "/tasks/0"),
    ]


async def test_provision_search_indexes_rejects_mismatched_primary_key() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response(primaryKey="uuid"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        with pytest.raises(SearchIndexError, match="primary key"):
            await provisioner.indexes()


async def test_provision_search_indexes_adopts_a_concurrent_creation() -> None:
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
        if request.method == "GET" and request.url.path == "/tasks/0":
            return httpx2.Response(200, json=task_response(0, "settingsUpdate"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_provisioner(httpx2.MockTransport(handler), retry=RETRY) as provisioner:
        await provisioner.indexes()

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("POST", "/indexes"),
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("PATCH", f"/indexes/{EVENTS_INDEX_UID}/settings"),
        ("GET", "/tasks/0"),
    ]


async def test_provision_search_indexes_rejects_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json={"uid": EVENTS_INDEX_UID})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        with pytest.raises(SearchIndexError, match="Invalid response"):
            await provisioner.indexes()


async def test_provision_search_indexes_rejects_mismatched_uid() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(
                200,
                json=index_response(uid="11111111-1111-4111-8111-111111111111"),
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        with pytest.raises(SearchIndexError, match="expected"):
            await provisioner.indexes()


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

    async with make_provisioner(httpx2.MockTransport(handler)) as provisioner:
        with pytest.raises(SearchIndexError, match="Failed to update index settings"):
            await provisioner.indexes()
