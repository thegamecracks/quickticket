"""Tests for rebuilding the events index from the database.

Reindexing reads events in batches, writes their documents, and prunes the
documents whose events are gone, so these tests replace the search backend with
a fake and seed a database to cover the whole run.

"""

import logging
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.search import (
    EVENTS_INDEX_UID,
    EventDocument,
    SearchIndexError,
    load_event_for_document,
    reindex_events,
)
from tests.fixtures.dataset import DatasetLoader
from tests.search.fakes import FakeSearchBackend, a_provisioned_backend
from tests.search.helpers import make_client


async def test_reindex_events_rebuilds_index_from_database(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="quickticket.search")
    monkeypatch.setattr("quickticket.search.reindex.REINDEX_BATCH_SIZE", 2)
    monkeypatch.setattr("quickticket.search.reindex.PRUNE_BATCH_SIZE", 2)
    await dataset_loader.load()
    events = sorted(dataset_loader.dataset.events, key=lambda event: event.id)
    async with make_session.begin() as session:
        # The wire format is pinned in tests/search/test_documents.py; the shared
        # loader here only says which documents reindexing has to write.
        expected_documents: list[dict[str, Any]] = []
        for event in events:
            loaded = await load_event_for_document(session, event.id)
            assert loaded is not None
            expected_documents.append(EventDocument.from_event(loaded).to_index_document())

    stale_id = "00000000-0000-0000-0000-000000000000"
    index_ids = [*[document["id"] for document in expected_documents], stale_id]
    fake = a_provisioned_backend(
        documents={EVENTS_INDEX_UID: {index_id: {"id": index_id} for index_id in index_ids}},
    )

    async with make_session.begin() as session:
        await reindex_events(session, make_client(fake))

    assert fake.documents[EVENTS_INDEX_UID] == {
        document["id"]: document for document in expected_documents
    }
    batches = [call[2] for call in fake.calls if call[0] == "add_documents"]
    assert all(len(batch) <= 2 for batch in batches)
    assert len(batches) > 1
    assert ("get_document_ids", EVENTS_INDEX_UID, "id", 0, 2) in fake.calls
    assert ("get_document_ids", EVENTS_INDEX_UID, "id", 2, 2) in fake.calls
    assert ("delete_documents", EVENTS_INDEX_UID, [stale_id]) in fake.calls
    assert "Indexed 2 events (2 total)" in caplog.text
    assert f"Reindexed {len(events)} events, removed 1 stale documents" in caplog.text


async def test_reindex_events_refuses_an_unprovisioned_index(
    dataset_loader: DatasetLoader,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await dataset_loader.load()
    fake = FakeSearchBackend()

    async with make_session.begin() as session:
        with pytest.raises(SearchIndexError, match="quickticket search init-indexes"):
            await reindex_events(session, make_client(fake))

    assert fake.calls == [("get_index", EVENTS_INDEX_UID)]
    assert EVENTS_INDEX_UID not in fake.indexes
