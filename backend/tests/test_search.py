import json
from pathlib import Path
from typing import Self

import httpx2
import pytest
from click.testing import CliRunner

from quickticket.cli import main
from quickticket.search import (
    EVENTS_INDEX_SPEC,
    EVENTS_INDEX_UID,
    SEARCH_KEY_DESCRIPTION,
    SEARCH_KEY_NAME,
    SEARCH_KEY_UID,
    SearchIndexError,
    SearchKeyError,
    SearchKeySpec,
    fetch_search_key,
    provision_search_indexes,
    provision_search_key,
)


def make_client(transport: httpx2.MockTransport) -> httpx2.Client:
    return httpx2.Client(
        transport=transport,
        base_url="http://search:7700",
        headers={"Authorization": "Bearer master-key"},
    )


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


def test_provision_search_key_creates_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(404, json={"code": "api_key_not_found"})
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(201, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        uid = provision_search_key(client, retry_timeout=0)

    assert uid == SEARCH_KEY_UID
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


def test_provision_search_key_uses_spec() -> None:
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

    with make_client(httpx2.MockTransport(handler)) as client:
        uid = provision_search_key(client, spec=spec, retry_timeout=0)

    assert uid == spec.uid
    assert json.loads(requests[-1].content) == {
        "uid": spec.uid,
        "name": spec.name,
        "description": spec.description,
        "actions": list(spec.actions),
        "indexes": list(spec.indexes),
        "expiresAt": None,
    }


def test_provision_search_key_leaves_matching_key_alone() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        uid = provision_search_key(client, retry_timeout=0)

    assert uid == SEARCH_KEY_UID
    assert [request.method for request in requests] == ["GET"]


def test_provision_search_key_updates_metadata_in_place() -> None:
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

    with make_client(httpx2.MockTransport(handler)) as client:
        uid = provision_search_key(client, retry_timeout=0)

    assert uid == SEARCH_KEY_UID
    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/keys/{SEARCH_KEY_UID}"),
        ("PATCH", f"/keys/{SEARCH_KEY_UID}"),
    ]
    assert json.loads(requests[-1].content) == {
        "name": SEARCH_KEY_NAME,
        "description": SEARCH_KEY_DESCRIPTION,
    }


def test_provision_search_key_replaces_key_with_other_permissions() -> None:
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

    with make_client(httpx2.MockTransport(handler)) as client:
        uid = provision_search_key(client, retry_timeout=0)

    assert uid == SEARCH_KEY_UID
    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/keys/{SEARCH_KEY_UID}"),
        ("DELETE", f"/keys/{SEARCH_KEY_UID}"),
        ("POST", "/keys"),
    ]


def test_provision_search_key_ignores_permission_order() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(
                200,
                json=existing_key(indexes=["venues", "organizations", "events"]),
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        provision_search_key(client, retry_timeout=0)


def test_provision_search_key_rejects_invalid_master_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(401, json={"message": "The provided API key is invalid."})

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchKeyError, match="master API key"),
    ):
        provision_search_key(client, retry_timeout=0)

    assert len(requests) == 1


def test_provision_search_key_retries_connection_errors() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1

        if attempts == 1:
            raise httpx2.ConnectError("Connection refused", request=request)
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        uid = provision_search_key(client, retry_timeout=1, retry_interval=0)

    assert uid == SEARCH_KEY_UID
    assert attempts == 2


def test_provision_search_key_retries_concurrent_creation() -> None:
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

    with make_client(httpx2.MockTransport(handler)) as client:
        uid = provision_search_key(client, retry_timeout=1, retry_interval=0)

    assert uid == SEARCH_KEY_UID
    assert attempts == 3


def test_provision_search_key_retries_server_errors() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1

        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            if attempts == 1:
                return httpx2.Response(503, json={"code": "unavailable"})
            return httpx2.Response(200, json=existing_key())
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        uid = provision_search_key(client, retry_timeout=1, retry_interval=0)

    assert uid == SEARCH_KEY_UID
    assert attempts == 2


def test_provision_search_key_reports_update_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json=existing_key(name="Old name"))
        if request.method == "PATCH" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(400, json={"code": "invalid_api_key_name"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchKeyError, match="Failed to update API key"),
    ):
        provision_search_key(client, retry_timeout=0)


def test_provision_search_key_times_out() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused", request=request)

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchKeyError, match="Timed out"),
    ):
        provision_search_key(client, retry_timeout=0)


async def test_fetch_search_key_rejects_invalid_master_key() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={"code": "invalid_api_key"})

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(handler),
    ) as client:
        with pytest.raises(SearchKeyError, match="master API key"):
            await fetch_search_key(
                client,
                url="http://search:7700",
                master_api_key="master-key",
            )


async def test_fetch_search_key_reports_server_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, json={"code": "internal"})

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(handler),
    ) as client:
        with pytest.raises(SearchKeyError, match="Failed to get API key"):
            await fetch_search_key(
                client,
                url="http://search:7700/",
                master_api_key="master-key",
            )


class FakeClient:
    """Stand in for httpx2.Client so the CLI test can inspect its kwargs."""

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        pass


@pytest.fixture
def search_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND__SEARCH__URL", "http://search:7700")
    monkeypatch.setenv("BACKEND__SEARCH__PUBLIC_URL", "http://127.0.0.1:7700")
    monkeypatch.setenv("BACKEND__SEARCH__MASTER_API_KEY", "SearchMasterAPIKey")


async def test_fetch_search_key_rejects_mismatched_uid() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json=existing_key(uid="11111111-1111-4111-8111-111111111111"),
        )

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(handler),
    ) as client:
        with pytest.raises(SearchKeyError, match="expected"):
            await fetch_search_key(
                client,
                url="http://search:7700",
                master_api_key="master-key",
            )


async def test_fetch_search_key_rejects_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"uid": SEARCH_KEY_UID})

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(handler),
    ) as client:
        with pytest.raises(SearchKeyError, match="Invalid API key response"):
            await fetch_search_key(
                client,
                url="http://search:7700",
                master_api_key="master-key",
            )


def test_provision_search_key_rejects_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/keys/{SEARCH_KEY_UID}":
            return httpx2.Response(200, json={"uid": SEARCH_KEY_UID})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchKeyError, match="Invalid API key response"),
    ):
        provision_search_key(client, retry_timeout=0)


def test_init_key_requires_search_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in (
        "BACKEND__SEARCH__URL",
        "BACKEND__SEARCH__PUBLIC_URL",
        "BACKEND__SEARCH__MASTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 1
    assert "Search is not configured" in result.output


def test_init_key_reports_invalid_search_settings(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BACKEND__SEARCH__MASTER_API_KEY", "short")

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 1
    assert "master_api_key" in result.output


def test_init_key_provisions_key(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[tuple[dict[str, object], str]] = []

    def fake_provision(client: FakeClient) -> str:
        calls.append((client.kwargs, "uid"))
        return SEARCH_KEY_UID

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr("quickticket.search.provision_search_key", fake_provision)

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 0
    assert calls == [
        (
            {
                "base_url": "http://search:7700/",
                "headers": {"Authorization": "Bearer SearchMasterAPIKey"},
                "timeout": 5,
            },
            "uid",
        ),
    ]


def test_init_key_reports_provisioning_failure(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fake_provision(client: FakeClient) -> str:
        raise SearchKeyError("Meilisearch is unreachable")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr("quickticket.search.provision_search_key", fake_provision)

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 1
    assert "Meilisearch is unreachable" in result.output


def index_response(**overrides: object) -> dict[str, object]:
    index: dict[str, object] = {
        "uid": EVENTS_INDEX_UID,
        "primaryKey": "id",
        "createdAt": "2024-01-01T00:00:00Z",
        "updatedAt": "2024-01-01T00:00:00Z",
    }
    index.update(overrides)
    return index


def test_provision_search_indexes_creates_index_and_applies_settings() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(404, json={"code": "index_not_found"})
        if request.method == "POST" and request.url.path == "/indexes":
            return httpx2.Response(202, json={"taskUid": 0})
        if (
            request.method == "PATCH"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/settings"
        ):
            return httpx2.Response(202, json={"taskUid": 1})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        provision_search_indexes(client, retry_timeout=0)

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("POST", "/indexes"),
        ("PATCH", f"/indexes/{EVENTS_INDEX_UID}/settings"),
    ]
    assert json.loads(requests[1].content) == {
        "uid": EVENTS_INDEX_UID,
        "primaryKey": "id",
    }
    assert json.loads(requests[2].content) == EVENTS_INDEX_SPEC.settings


def test_provision_search_indexes_applies_settings_to_existing_index() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response())
        if (
            request.method == "PATCH"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/settings"
        ):
            return httpx2.Response(202, json={"taskUid": 0})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        provision_search_indexes(client, retry_timeout=0)

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("PATCH", f"/indexes/{EVENTS_INDEX_UID}/settings"),
    ]


def test_provision_search_indexes_rejects_mismatched_primary_key() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response(primaryKey="uuid"))
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchIndexError, match="primary key"),
    ):
        provision_search_indexes(client, retry_timeout=0)


def test_provision_search_indexes_retries_concurrent_creation() -> None:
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
            return httpx2.Response(202, json={"taskUid": 0})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        provision_search_indexes(client, retry_timeout=1, retry_interval=0)

    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("POST", "/indexes"),
        ("GET", f"/indexes/{EVENTS_INDEX_UID}"),
        ("PATCH", f"/indexes/{EVENTS_INDEX_UID}/settings"),
    ]


def test_provision_search_indexes_rejects_malformed_response() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json={"uid": EVENTS_INDEX_UID})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchIndexError, match="Invalid index response"),
    ):
        provision_search_indexes(client, retry_timeout=0)


def test_provision_search_indexes_rejects_mismatched_uid() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(
                200,
                json=index_response(uid="11111111-1111-4111-8111-111111111111"),
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchIndexError, match="expected"),
    ):
        provision_search_indexes(client, retry_timeout=0)


def test_provision_search_indexes_reports_settings_failure() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == f"/indexes/{EVENTS_INDEX_UID}":
            return httpx2.Response(200, json=index_response())
        if (
            request.method == "PATCH"
            and request.url.path == f"/indexes/{EVENTS_INDEX_UID}/settings"
        ):
            return httpx2.Response(400, json={"code": "invalid_index_settings"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchIndexError, match="Failed to update index settings"),
    ):
        provision_search_indexes(client, retry_timeout=0)


def test_init_indexes_provisions_indexes(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[dict[str, object]] = []

    def fake_provision(client: FakeClient) -> None:
        calls.append(client.kwargs)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr("quickticket.search.provision_search_indexes", fake_provision)

    result = CliRunner().invoke(main, ["search", "init-indexes"])

    assert result.exit_code == 0
    assert calls == [
        {
            "base_url": "http://search:7700/",
            "headers": {"Authorization": "Bearer SearchMasterAPIKey"},
            "timeout": 5,
        },
    ]


def test_init_indexes_requires_search_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in (
        "BACKEND__SEARCH__URL",
        "BACKEND__SEARCH__PUBLIC_URL",
        "BACKEND__SEARCH__MASTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    result = CliRunner().invoke(main, ["search", "init-indexes"])

    assert result.exit_code == 1
    assert "Search is not configured" in result.output


def test_init_indexes_reports_provisioning_failure(
    search_env: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fake_provision(client: FakeClient) -> None:
        raise SearchIndexError("Meilisearch is unreachable")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr("quickticket.search.provision_search_indexes", fake_provision)

    result = CliRunner().invoke(main, ["search", "init-indexes"])

    assert result.exit_code == 1
    assert "Meilisearch is unreachable" in result.output
