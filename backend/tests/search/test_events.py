"""Tests for writing event documents to the events index.

:class:`EventIndex` runs over the Meilisearch request seam, so these tests fake
the SDK's HTTP transport to cover batching, waiting for the tasks Meilisearch
enqueues, and pruning the documents whose events are gone.

"""

import json

import httpx2
import pytest

from quickticket.search import EVENTS_INDEX_UID, SearchError
from tests.search.helpers import make_index, task_response


async def test_add_indexes_batch_and_waits() -> None:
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

    async with make_index(httpx2.MockTransport(handler)) as index:
        await index.add(documents)

    assert [(request.method, request.url.path) for request in requests] == [
        ("POST", f"/indexes/{EVENTS_INDEX_UID}/documents"),
        ("GET", "/tasks/7"),
    ]
    assert json.loads(requests[0].content) == documents


async def test_add_reports_failed_task() -> None:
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

    async with make_index(httpx2.MockTransport(handler)) as index:
        with pytest.raises(SearchError, match="Invalid document"):
            await index.add([{"id": "event-1"}])


async def test_prune_deletes_only_orphans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("quickticket.search.events.DOCUMENT_BATCH_SIZE", 2)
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

    async with make_index(httpx2.MockTransport(handler)) as index:
        removed = await index.prune({"keep-1", "keep-2"})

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
