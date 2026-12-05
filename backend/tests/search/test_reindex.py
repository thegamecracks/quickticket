"""Tests for rebuilding the events index from the database.

Reindexing reads events in batches, writes their documents, and prunes the
documents whose events are gone, so these tests fake the SDK's HTTP transport
and seed a database to cover the whole run.

"""

import json
import logging
from typing import Any

import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.search import (
    EVENTS_INDEX_UID,
    EventDocument,
    load_event_for_document,
    reindex_events,
)
from tests.fixtures.dataset import DatasetLoader
from tests.search.helpers import index_response, make_index, task_response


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
        make_index(httpx2.MockTransport(handler)) as index,
        make_session.begin() as session,
    ):
        await reindex_events(session, index)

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
