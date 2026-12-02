import json
from typing import Self

import httpx2
import pytest
from click.testing import CliRunner

from quickticket.cli import main
from quickticket.search import SearchKeyError, provision_search_key


def make_client(transport: httpx2.MockTransport) -> httpx2.Client:
    return httpx2.Client(
        transport=transport,
        base_url="http://search:8108",
        headers={"X-TYPESENSE-API-KEY": "admin-key"},
    )


def test_provision_search_key_creates_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/keys":
            return httpx2.Response(200, json={"keys": []})
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(201, json={"id": 7})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        key_id = provision_search_key(client, api_key="new-search-key", retry_timeout=0)

    assert key_id == 7
    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", "/keys"),
        ("POST", "/keys"),
    ]
    assert json.loads(requests[-1].content) == {
        "description": "QuickTicket search-only key",
        "actions": ["documents:search"],
        "collections": ["events", "venues", "organizations"],
        "value": "new-search-key",
    }


def test_provision_search_key_replaces_existing_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/keys":
            return httpx2.Response(
                200,
                json={
                    "keys": [
                        {
                            "id": 3,
                            "description": "QuickTicket search-only key",
                            "value_prefix": "old-",
                        },
                    ],
                },
            )
        if request.method == "DELETE" and request.url.path == "/keys/3":
            return httpx2.Response(200, json={"id": 3})
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(201, json={"id": 4})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        key_id = provision_search_key(client, api_key="new-search-key", retry_timeout=0)

    assert key_id == 4
    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", "/keys"),
        ("DELETE", "/keys/3"),
        ("POST", "/keys"),
    ]


def test_provision_search_key_leaves_other_keys_alone() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/keys":
            return httpx2.Response(
                200,
                json={
                    "keys": [
                        {
                            "id": 9,
                            "description": "Another key",
                            "value_prefix": "anot",
                        },
                    ],
                },
            )
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(201, json={"id": 10})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        key_id = provision_search_key(client, api_key="new-search-key", retry_timeout=0)

    assert key_id == 10
    assert [request.method for request in requests] == ["GET", "POST"]


def test_provision_search_key_rejects_invalid_admin_key() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(401, json={"message": "Forbidden"})

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchKeyError, match="admin API key"),
    ):
        provision_search_key(client, api_key="new-search-key", retry_timeout=0)

    assert len(requests) == 1


def test_provision_search_key_retries_connection_errors() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1

        if attempts == 1:
            raise httpx2.ConnectError("Connection refused", request=request)
        if request.method == "GET" and request.url.path == "/keys":
            return httpx2.Response(200, json={"keys": []})
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(201, json={"id": 7})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with make_client(httpx2.MockTransport(handler)) as client:
        key_id = provision_search_key(
            client,
            api_key="new-search-key",
            retry_timeout=1,
            retry_interval=0,
        )

    assert key_id == 7
    assert attempts == 3


def test_provision_search_key_times_out() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused", request=request)

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchKeyError, match="Timed out"),
    ):
        provision_search_key(client, api_key="new-search-key", retry_timeout=0)


def test_provision_search_key_reports_conflicting_value() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == "/keys":
            return httpx2.Response(
                200,
                json={
                    "keys": [
                        {
                            "id": 5,
                            "description": "Manual key",
                            "value_prefix": "new-",
                        },
                    ],
                },
            )
        if request.method == "POST" and request.url.path == "/keys":
            return httpx2.Response(409, json={"message": "API key generation conflict."})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with (
        make_client(httpx2.MockTransport(handler)) as client,
        pytest.raises(SearchKeyError, match=r"id=5 description='Manual key'"),
    ):
        provision_search_key(client, api_key="new-search-key", retry_timeout=0)


def test_init_key_requires_admin_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SEARCH_ADMIN_API_KEY", raising=False)
    monkeypatch.setenv("SEARCH_ONLY_API_KEY", "new-search-key")

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 1
    assert "SEARCH_ADMIN_API_KEY is not set" in result.output


def test_init_key_provisions_key(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[dict[str, object], str]] = []

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            pass

    def fake_provision(client: FakeClient, *, api_key: str) -> int:
        calls.append((client.kwargs, api_key))
        return 1

    monkeypatch.setenv("SEARCH_URL", "http://search:8108")
    monkeypatch.setenv("SEARCH_ADMIN_API_KEY", "admin-key")
    monkeypatch.setenv("SEARCH_ONLY_API_KEY", "new-search-key")
    monkeypatch.setattr("httpx2.Client", FakeClient)
    monkeypatch.setattr("quickticket.search.provision_search_key", fake_provision)

    result = CliRunner().invoke(main, ["search", "init-key"])

    assert result.exit_code == 0
    assert calls == [
        (
            {
                "base_url": "http://search:8108",
                "headers": {"X-TYPESENSE-API-KEY": "admin-key"},
                "timeout": 5,
            },
            "new-search-key",
        ),
    ]
