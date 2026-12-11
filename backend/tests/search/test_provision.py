"""Tests for reconciling the search-only key and the search indexes.

:class:`SearchProvisioner` runs over the Meilisearch client seam, so these
tests drive it over a fake backend to cover each reconcile branch and the checks
the policies add on top of the seam.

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
from quickticket.search.backends import SearchInvalidResponse
from tests.search.fakes import FakeSearchBackend, a_key, an_index
from tests.search.helpers import make_provisioner


async def test_provision_search_key_creates_key() -> None:
    fake = FakeSearchBackend()

    provisioner = make_provisioner(fake)
    await provisioner.key()

    assert fake.calls == [
        ("get_key", SEARCH_KEY_UID),
        ("create_key", DEFAULT_SEARCH_KEY_SPEC),
    ]
    assert SEARCH_KEY_UID in fake.keys


async def test_provision_search_key_uses_spec() -> None:
    spec = SearchKeySpec(
        uid="11111111-1111-4111-8111-111111111111",
        name="Custom key",
        description="Custom description",
        actions=("search",),
        indexes=("events",),
    )
    fake = FakeSearchBackend()

    provisioner = make_provisioner(fake)
    await provisioner.key(spec=spec)

    assert fake.calls == [("get_key", spec.uid), ("create_key", spec)]
    assert spec.uid in fake.keys


async def test_provision_search_key_leaves_matching_key_alone() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key()})

    provisioner = make_provisioner(fake)
    await provisioner.key()

    assert fake.calls == [("get_key", SEARCH_KEY_UID)]


async def test_provision_search_key_updates_metadata_in_place() -> None:
    fake = FakeSearchBackend(
        keys={SEARCH_KEY_UID: a_key(name="Old name", description="Old description")},
    )

    provisioner = make_provisioner(fake)
    await provisioner.key()

    assert [call[0] for call in fake.calls] == ["get_key", "update_key"]
    key = fake.keys[SEARCH_KEY_UID]
    assert key.name == SEARCH_KEY_NAME
    assert key.description == SEARCH_KEY_DESCRIPTION


async def test_provision_search_key_replaces_key_with_other_permissions() -> None:
    fake = FakeSearchBackend(keys={SEARCH_KEY_UID: a_key(actions=("search", "documents.add"))})

    provisioner = make_provisioner(fake)
    await provisioner.key()

    assert [call[0] for call in fake.calls] == ["get_key", "delete_key", "create_key"]
    assert fake.keys[SEARCH_KEY_UID].actions == ("search",)


async def test_provision_search_key_ignores_permission_order() -> None:
    fake = FakeSearchBackend(
        keys={SEARCH_KEY_UID: a_key(indexes=("venues", "organizations", "events"))},
    )

    provisioner = make_provisioner(fake)
    await provisioner.key()

    assert fake.calls == [("get_key", SEARCH_KEY_UID)]


async def test_provision_search_key_adopts_a_concurrent_creation() -> None:
    fake = FakeSearchBackend()
    fake.before("create_key", lambda: fake.keys.__setitem__(SEARCH_KEY_UID, a_key()))

    provisioner = make_provisioner(fake)
    await provisioner.key()

    assert [call[0] for call in fake.calls] == ["get_key", "create_key", "get_key"]
    assert fake.keys[SEARCH_KEY_UID].name == SEARCH_KEY_NAME


async def test_provision_search_indexes_creates_index_and_applies_settings() -> None:
    fake = FakeSearchBackend()

    provisioner = make_provisioner(fake)
    await provisioner.indexes()

    assert [call[0] for call in fake.calls] == [
        "get_index",
        "create_index",
        "update_settings",
        "wait_for_task",
    ]
    assert fake.calls[1][:3] == (
        "create_index",
        EVENTS_INDEX_UID,
        EVENTS_INDEX_SPEC.primary_key,
    )
    assert fake.calls[2] == ("update_settings", EVENTS_INDEX_UID, EVENTS_INDEX_SPEC.settings)
    assert EVENTS_INDEX_UID in fake.indexes


async def test_provision_search_indexes_applies_settings_to_existing_index() -> None:
    fake = FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index()})

    provisioner = make_provisioner(fake)
    await provisioner.indexes()

    assert [call[0] for call in fake.calls] == [
        "get_index",
        "update_settings",
        "wait_for_task",
    ]


async def test_provision_search_indexes_rejects_mismatched_primary_key() -> None:
    fake = FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index(primary_key="uuid")})

    provisioner = make_provisioner(fake)
    with pytest.raises(SearchIndexError, match="primary key"):
        await provisioner.indexes()


async def test_provision_search_indexes_adopts_a_concurrent_creation() -> None:
    fake = FakeSearchBackend()
    fake.before("create_index", lambda: fake.indexes.__setitem__(EVENTS_INDEX_UID, an_index()))

    provisioner = make_provisioner(fake)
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

    provisioner = make_provisioner(fake)
    with pytest.raises(SearchIndexError, match="Invalid response"):
        await provisioner.indexes()


async def test_provision_search_indexes_rejects_mismatched_uid() -> None:
    fake = FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index(uid="other")})

    provisioner = make_provisioner(fake)
    with pytest.raises(SearchIndexError, match="expected"):
        await provisioner.indexes()


async def test_provision_search_indexes_reports_an_index_that_is_not_ready() -> None:
    fake = FakeSearchBackend()

    def adopt_then_remove() -> None:
        # The creation task is still running, so the index is not readable yet.
        fake.indexes[EVENTS_INDEX_UID] = an_index()
        fake.before("get_index", fake.indexes.clear)

    fake.before("create_index", adopt_then_remove)

    provisioner = make_provisioner(fake)
    with pytest.raises(SearchIndexError, match="init-indexes"):
        await provisioner.indexes()


class LostKeyBackend(FakeSearchBackend):
    """Report every creation as lost without storing the key."""

    async def create_key(self, spec: SearchKeySpec) -> bool:
        self.calls.append(("create_key", spec))
        return False


async def test_provision_search_key_raises_when_created_key_disappears() -> None:
    fake = LostKeyBackend()

    provisioner = make_provisioner(fake)
    with pytest.raises(SearchKeyError, match="disappeared while provisioning"):
        await provisioner.key()

    assert [call[0] for call in fake.calls] == ["get_key", "create_key", "get_key"]
