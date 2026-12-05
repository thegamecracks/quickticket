"""Tests for the seam every Meilisearch request goes through.

The seam classifies its backend's failures, retries the transient ones until a
deadline, waits for the tasks a call enqueues, and translates what is left, so
these tests drive it over a fake backend and observe the calls it sends.

"""

import pytest

from quickticket.search import (
    DEFAULT_SEARCH_KEY_SPEC,
    EVENTS_INDEX_SPEC,
    EVENTS_INDEX_UID,
    NO_RETRY,
    SEARCH_KEY_UID,
    RetryPolicy,
    SearchDocumentError,
    SearchError,
    SearchIndexError,
    SearchKeyError,
    TaskStatus,
)
from quickticket.search._backends import (
    SearchInvalidResponse,
    SearchRejected,
    SearchUnavailable,
)
from tests.search.fakes import FakeSearchBackend, a_key, an_index
from tests.search.helpers import RETRY, make_client

EXHAUSTED = RetryPolicy(deadline=0.05, interval=0.1)
"""A policy that runs out after a second attempt without looping for a second."""


async def test_attempt_retries_server_errors() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(503, "unavailable"))

    client = make_client(fake, retry=RETRY)
    key = await client.read_key(SEARCH_KEY_UID)

    assert key == "search-key"
    assert fake.calls == [("get_key", SEARCH_KEY_UID), ("get_key", SEARCH_KEY_UID)]


async def test_attempt_retries_rate_limits() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(429, "too_many_requests"))

    client = make_client(fake, retry=RETRY)
    await client.read_key(SEARCH_KEY_UID)

    assert len(fake.calls) == 2


async def test_attempt_retries_transport_errors() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchUnavailable("Connection refused"))

    client = make_client(fake, retry=RETRY)
    await client.read_key(SEARCH_KEY_UID)

    assert len(fake.calls) == 2


async def test_attempt_rejects_a_permanent_failure() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(400, "invalid_api_key"))

    client = make_client(fake, retry=RETRY)
    with pytest.raises(SearchKeyError, match="Failed to get API key"):
        await client.read_key(SEARCH_KEY_UID)

    assert len(fake.calls) == 1


async def test_attempt_reports_the_failure_that_outlasted_the_deadline() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(500, "internal"))
    fake.fail_next("get_key", SearchRejected(500, "internal"))

    client = make_client(fake, retry=EXHAUSTED)
    with pytest.raises(SearchError, match=r"Failed to get API key.*after 2 attempts"):
        await client.read_key(SEARCH_KEY_UID)


async def test_attempt_without_retry_sends_one_request() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(500, "internal"))

    client = make_client(fake, retry=NO_RETRY)
    with pytest.raises(SearchError, match="Failed to get API key"):
        await client.read_key(SEARCH_KEY_UID)

    assert len(fake.calls) == 1


async def test_find_key_returns_none_for_a_missing_key() -> None:
    client = make_client(FakeSearchBackend())
    assert await client.find_key(SEARCH_KEY_UID) is None


async def test_read_key_raises_for_a_missing_key() -> None:
    client = make_client(FakeSearchBackend())
    with pytest.raises(SearchKeyError, match="does not exist"):
        await client.read_key(SEARCH_KEY_UID)


async def test_create_key_returns_false_for_a_concurrent_creation() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})

    client = make_client(fake, retry=RETRY)
    created = await client.create_key(DEFAULT_SEARCH_KEY_SPEC)

    assert created is False
    assert fake.calls == [("create_key", DEFAULT_SEARCH_KEY_SPEC)]


async def test_attempt_rejects_an_unexpected_conflict() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("update_key", SearchRejected(409, "conflict"))

    client = make_client(fake, retry=RETRY)
    with pytest.raises(SearchKeyError, match="Failed to update API key"):
        await client.update_key(SEARCH_KEY_UID, name="New name", description="")

    assert len(fake.calls) == 1


async def test_attempt_rejects_a_master_key_problem() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(401, "The provided API key is invalid."))

    client = make_client(fake, retry=RETRY)
    with pytest.raises(SearchKeyError, match="master API key"):
        await client.read_key(SEARCH_KEY_UID)


async def test_attempt_rejects_a_malformed_response() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchInvalidResponse("uid"))

    client = make_client(fake)
    with pytest.raises(SearchKeyError, match="Invalid response"):
        await client.read_key(SEARCH_KEY_UID)


async def test_submit_waits_for_the_enqueued_task() -> None:
    fake = FakeSearchBackend()
    documents = [{"id": "event-1"}]

    client = make_client(fake)
    await client.write_documents(EVENTS_INDEX_UID, documents)

    assert fake.calls[0] == ("add_documents", EVENTS_INDEX_UID, documents)
    assert fake.calls[1][:2] == ("wait_for_task", 1)


async def test_submit_retries_a_failed_wait() -> None:
    fake = FakeSearchBackend()
    fake.fail_next("wait_for_task", SearchUnavailable("Connection refused"))

    client = make_client(fake, retry=RETRY)
    await client.write_documents(EVENTS_INDEX_UID, [{"id": "event-1"}])

    assert [call[0] for call in fake.calls] == [
        "add_documents",
        "wait_for_task",
        "wait_for_task",
    ]


async def test_submit_reports_a_failed_task() -> None:
    fake = FakeSearchBackend(tasks={1: TaskStatus("failed", "Invalid document")})

    client = make_client(fake)
    with pytest.raises(
        SearchDocumentError,
        match="Failed to index documents: Invalid document",
    ):
        await client.write_documents(EVENTS_INDEX_UID, [{"id": "event-1"}])


async def test_submit_reports_a_canceled_task() -> None:
    fake = FakeSearchBackend(tasks={1: TaskStatus("canceled")})

    client = make_client(fake)
    with pytest.raises(SearchDocumentError, match="canceled"):
        await client.write_documents(EVENTS_INDEX_UID, [{"id": "event-1"}])


async def test_submit_reports_a_failed_settings_update() -> None:
    fake = FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index()})
    fake.fail_next("update_settings", SearchRejected(400, "invalid_index_settings"))

    client = make_client(fake)
    with pytest.raises(SearchIndexError, match="Failed to update index settings"):
        await client.apply_settings(EVENTS_INDEX_UID, EVENTS_INDEX_SPEC.settings)


async def test_attempt_stops_after_the_retry_count() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(503, "unavailable"))
    fake.fail_next("get_key", SearchRejected(503, "unavailable"))

    client = make_client(fake, retry=RetryPolicy(deadline=60, interval=0, retries=1))
    with pytest.raises(SearchError, match=r"after 2 attempts"):
        await client.read_key(SEARCH_KEY_UID)

    assert len(fake.calls) == 2


async def test_submit_shares_one_budget_with_the_wait() -> None:
    fake = FakeSearchBackend()
    fake.fail_next("wait_for_task", SearchUnavailable("Connection refused"))

    client = make_client(fake, retry=RetryPolicy(deadline=0.2, interval=0.05))
    await client.write_documents(EVENTS_INDEX_UID, [{"id": "event-1"}])

    timeouts = [call[2] for call in fake.calls if call[0] == "wait_for_task"]
    assert len(timeouts) == 2
    assert 0 < timeouts[1] < timeouts[0] <= 0.2


async def test_submit_reports_a_budget_that_ran_out_before_the_wait() -> None:
    fake = FakeSearchBackend()

    client = make_client(fake, retry=RetryPolicy(deadline=0, interval=0))
    with pytest.raises(SearchError, match="retry budget ran out"):
        await client.write_documents(EVENTS_INDEX_UID, [{"id": "event-1"}])

    assert [call[0] for call in fake.calls] == ["add_documents"]


async def test_no_retry_still_waits_for_the_task() -> None:
    fake = FakeSearchBackend()

    client = make_client(fake, retry=NO_RETRY)
    await client.write_documents(EVENTS_INDEX_UID, [{"id": "event-1"}])

    timeouts = [call[2] for call in fake.calls if call[0] == "wait_for_task"]
    assert len(timeouts) == 1
    assert timeouts[0] > 0


async def test_create_index_retries_with_what_is_left_of_the_budget() -> None:
    fake = FakeSearchBackend()
    fake.fail_next("create_index", SearchUnavailable("timeout"))

    client = make_client(fake, retry=RetryPolicy(deadline=0.2, interval=0))
    assert await client.create_index(EVENTS_INDEX_UID, "id") is True

    timeouts = [call[3] for call in fake.calls if call[0] == "create_index"]
    assert len(timeouts) == 2
    assert 0 < timeouts[1] < timeouts[0] <= 0.2
