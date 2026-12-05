"""Tests for writing event documents to the events index.

:class:`EventIndex` runs over the Meilisearch request seam, so these tests drive
it over a fake backend to cover batching, waiting for the tasks Meilisearch
enqueues, and pruning the documents whose events are gone.

"""

from typing import Any

import pytest

from quickticket.search import EVENTS_INDEX_UID, SearchDocumentError
from quickticket.search._backends import TaskStatus
from tests.search.fakes import FakeSearchBackend
from tests.search.helpers import make_index


async def test_add_indexes_batch_and_waits() -> None:
    fake = FakeSearchBackend()
    documents = [{"id": "event-1"}, {"id": "event-2"}]

    async with make_index(fake) as index:
        await index.add(documents)

    assert fake.calls == [
        ("add_documents", EVENTS_INDEX_UID, documents),
        ("wait_for_task", 1),
    ]
    assert fake.documents[EVENTS_INDEX_UID] == {
        "event-1": documents[0],
        "event-2": documents[1],
    }


async def test_add_reports_failed_task() -> None:
    fake = FakeSearchBackend(tasks={1: TaskStatus("failed", "Invalid document")})

    async with make_index(fake) as index:
        with pytest.raises(SearchDocumentError, match="Invalid document"):
            await index.add([{"id": "event-1"}])


async def test_prune_deletes_only_orphans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("quickticket.search.events.DOCUMENT_BATCH_SIZE", 2)
    documents: dict[str, dict[str, Any]] = {
        "keep-1": {"id": "keep-1"},
        "stale-1": {"id": "stale-1"},
        "keep-2": {"id": "keep-2"},
    }
    fake = FakeSearchBackend(documents={EVENTS_INDEX_UID: documents})

    async with make_index(fake) as index:
        removed = await index.prune({"keep-1", "keep-2"})

    assert removed == 1
    assert list(fake.documents[EVENTS_INDEX_UID]) == ["keep-1", "keep-2"]
    assert ("get_document_ids", EVENTS_INDEX_UID, "id", 0, 2) in fake.calls
    assert ("get_document_ids", EVENTS_INDEX_UID, "id", 2, 2) in fake.calls
    assert ("delete_documents", EVENTS_INDEX_UID, ["stale-1"]) in fake.calls
