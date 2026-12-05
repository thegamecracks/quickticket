"""Tests for reconciling the search-only key and the search indexes.

:class:`SearchProvisioner` runs over the Meilisearch request seam, so these
tests drive it over a fake backend to cover each reconcile branch, the retries
the seam performs, and the errors the CLI reports.

"""

import pytest

from quickticket.search import (
    DEFAULT_SEARCH_KEY_SPEC,
    EVENTS_INDEX_SPEC,
    EVENTS_INDEX_UID,
    SEARCH_KEY_DESCRIPTION,
    SEARCH_KEY_NAME,
    SEARCH_KEY_UID,
    SearchIndexError,
    SearchKeyError,
    SearchKeySpec,
)
from quickticket.search._backends import (
    SearchInvalidResponse,
    SearchRejected,
    SearchUnavailable,
)
from tests.search.fakes import FakeSearchBackend, a_key, an_index
from tests.search.helpers import RETRY, make_provisioner, make_request


async def test_provision_search_key_creates_key() -> None:
    fake = FakeSearchBackend()

    async with make_provisioner(fake) as provisioner:
        await provisioner.key()

    assert fake.calls == [
        ("get_key", SEARCH_KEY_UID),
        ("create_key", DEFAULT_SEARCH_KEY_SPEC),
    ]
    key = fake.keys[SEARCH_KEY_UID]
    assert key.name == SEARCH_KEY_NAME
    assert key.description == SEARCH_KEY_DESCRIPTION
    assert key.actions == ["search"]
    assert key.indexes == ["events", "venues", "organizations"]


async def test_provision_search_key_uses_spec() -> None:
    spec = SearchKeySpec(
        uid="11111111-1111-4111-8111-111111111111",
        name="Custom key",
        description="Custom description",
        actions=("search",),
        indexes=("events",),
    )
    fake = FakeSearchBackend()

    async with make_provisioner(fake) as provisioner:
        await provisioner.key(spec=spec)

    assert fake.calls == [("get_key", spec.uid), ("create_key", spec)]
    key = fake.keys[spec.uid]
    assert (key.name, key.description) == (spec.name, spec.description)
    assert (key.actions, key.indexes) == (list(spec.actions), list(spec.indexes))


async def test_provision_search_key_leaves_matching_key_alone() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})

    async with make_provisioner(fake) as provisioner:
        await provisioner.key()

    assert fake.calls == [("get_key", SEARCH_KEY_UID)]


async def test_provision_search_key_updates_metadata_in_place() -> None:
    fake = FakeSearchBackend(
        keys={SEARCH_KEY_UID: a_key(name="Old name", description="Old description")},
    )

    async with make_provisioner(fake) as provisioner:
        await provisioner.key()

    assert [call[0] for call in fake.calls] == ["get_key", "update_key"]
    key = fake.keys[SEARCH_KEY_UID]
    assert key.name == SEARCH_KEY_NAME
    assert key.description == SEARCH_KEY_DESCRIPTION


async def test_provision_search_key_replaces_key_with_other_permissions() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key(actions=["search", "documents.add"])})

    async with make_provisioner(fake) as provisioner:
        await provisioner.key()

    assert [call[0] for call in fake.calls] == ["get_key", "delete_key", "create_key"]
    assert fake.keys[SEARCH_KEY_UID].actions == ["search"]


async def test_provision_search_key_ignores_permission_order() -> None:
    fake = FakeSearchBackend(
        keys={SEARCH_KEY_UID: a_key(indexes=["venues", "organizations", "events"])},
    )

    async with make_provisioner(fake) as provisioner:
        await provisioner.key()

    assert fake.calls == [("get_key", SEARCH_KEY_UID)]


async def test_provision_search_key_rejects_invalid_master_key() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(401, "The provided API key is invalid."))

    async with make_provisioner(fake) as provisioner:
        with pytest.raises(SearchKeyError, match="master API key"):
            await provisioner.key()

    assert len(fake.calls) == 1


async def test_provision_search_key_retries_connection_errors() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchUnavailable("Connection refused"))

    async with make_provisioner(fake, retry=RETRY) as provisioner:
        await provisioner.key()

    assert len(fake.calls) == 2


async def test_provision_search_key_adopts_a_concurrent_creation() -> None:
    fake = FakeSearchBackend()
    fake.before("create_key", lambda: fake.keys.__setitem__(SEARCH_KEY_UID, a_key()))

    async with make_provisioner(fake, retry=RETRY) as provisioner:
        await provisioner.key()

    assert [call[0] for call in fake.calls] == ["get_key", "create_key", "get_key"]
    assert fake.keys[SEARCH_KEY_UID].name == SEARCH_KEY_NAME


async def test_provision_search_key_retries_server_errors() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(503, "unavailable"))

    async with make_provisioner(fake, retry=RETRY) as provisioner:
        await provisioner.key()

    assert len(fake.calls) == 2


async def test_provision_search_key_reports_update_failure() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key(name="Old name")})
    fake.fail_next("update_key", SearchRejected(400, "invalid_api_key_name"))

    async with make_provisioner(fake) as provisioner:
        with pytest.raises(SearchKeyError, match="Failed to update API key"):
            await provisioner.key()


async def test_provision_search_key_times_out() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchUnavailable("Connection refused"))

    async with make_provisioner(fake) as provisioner:
        with pytest.raises(SearchKeyError, match="Failed to get API key"):
            await provisioner.key()


async def test_read_search_key_rejects_invalid_master_key() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(401, "invalid_api_key"))

    async with make_request(fake) as request:
        with pytest.raises(SearchKeyError, match="master API key"):
            await request.read_key(SEARCH_KEY_UID)


async def test_read_search_key_reports_server_error() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchRejected(500, "internal"))

    async with make_request(fake) as request:
        with pytest.raises(SearchKeyError, match="Failed to get API key"):
            await request.read_key(SEARCH_KEY_UID)


async def test_read_search_key_rejects_malformed_response() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchInvalidResponse("uid"))

    async with make_request(fake) as request:
        with pytest.raises(SearchKeyError, match="Invalid response"):
            await request.read_key(SEARCH_KEY_UID)


async def test_provision_search_key_rejects_malformed_response() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})
    fake.fail_next("get_key", SearchInvalidResponse("uid"))

    async with make_provisioner(fake) as provisioner:
        with pytest.raises(SearchKeyError, match="Invalid response"):
            await provisioner.key()


async def test_provision_search_indexes_creates_index_and_applies_settings() -> None:
    fake = FakeSearchBackend()

    async with make_provisioner(fake) as provisioner:
        await provisioner.indexes()

    assert [call[0] for call in fake.calls] == [
        "get_index",
        "create_index",
        "update_settings",
        "wait_for_task",
    ]
    assert fake.calls[1] == (
        "create_index",
        EVENTS_INDEX_UID,
        EVENTS_INDEX_SPEC.primary_key,
    )
    assert fake.calls[2] == ("update_settings", EVENTS_INDEX_UID, EVENTS_INDEX_SPEC.settings)
    assert EVENTS_INDEX_UID in fake.indexes


async def test_provision_search_indexes_applies_settings_to_existing_index() -> None:
    fake = FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index()})

    async with make_provisioner(fake) as provisioner:
        await provisioner.indexes()

    assert [call[0] for call in fake.calls] == [
        "get_index",
        "update_settings",
        "wait_for_task",
    ]


async def test_provision_search_indexes_rejects_mismatched_primary_key() -> None:
    fake = FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index(primaryKey="uuid")})

    async with make_provisioner(fake) as provisioner:
        with pytest.raises(SearchIndexError, match="primary key"):
            await provisioner.indexes()


async def test_provision_search_indexes_adopts_a_concurrent_creation() -> None:
    fake = FakeSearchBackend()
    fake.before("create_index", lambda: fake.indexes.__setitem__(EVENTS_INDEX_UID, an_index()))

    async with make_provisioner(fake, retry=RETRY) as provisioner:
        await provisioner.indexes()

    assert [call[0] for call in fake.calls] == [
        "get_index",
        "create_index",
        "get_index",
        "update_settings",
        "wait_for_task",
    ]


async def test_provision_search_indexes_rejects_malformed_response() -> None:
    fake = FakeSearchBackend()
    fake.fail_next("get_index", SearchInvalidResponse("uid"))

    async with make_provisioner(fake) as provisioner:
        with pytest.raises(SearchIndexError, match="Invalid response"):
            await provisioner.indexes()


async def test_provision_search_indexes_rejects_mismatched_uid() -> None:
    fake = FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index(uid="other")})

    async with make_provisioner(fake) as provisioner:
        with pytest.raises(SearchIndexError, match="expected"):
            await provisioner.indexes()


async def test_provision_search_indexes_reports_settings_failure() -> None:
    fake = FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index()})
    fake.fail_next("update_settings", SearchRejected(400, "invalid_index_settings"))

    async with make_provisioner(fake) as provisioner:
        with pytest.raises(SearchIndexError, match="Failed to update index settings"):
            await provisioner.indexes()
