"""Reconciling the Meilisearch instance with QuickTicket's key and indexes.

The CLI runs these policies. Every step is idempotent, and work a concurrent
provisioner did first is adopted rather than overwritten, so re-running a
command converges on the spec instead of failing on what already exists.

"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from meilisearch_python_sdk.models.client import Key, KeyUpdate
from meilisearch_python_sdk.models.index import IndexInfo

from quickticket.search.documents import SEARCH_INDEX_SPECS
from quickticket.search.request import SearchIndexError, SearchKeyError, SearchRequest
from quickticket.search.specs import (
    DEFAULT_SEARCH_KEY_SPEC,
    SEARCH_KEY_UID,
    SearchIndexSpec,
    SearchKeySpec,
)

__all__ = ("SearchProvisioner",)

log = logging.getLogger(__name__)


@dataclass(kw_only=True, repr=False)
class SearchProvisioner:
    """Reads and reconciles the search-only API key and the search indexes."""

    request: SearchRequest

    async def read_key(self, uid: str = SEARCH_KEY_UID) -> str:
        """Read the value of the search-only API key.

        :param uid: The UID of the key to read.
        :returns: The key's value.
        :raises SearchKeyError: If the key does not exist or cannot be read.

        """
        key = await self._read_key(uid)
        if key is None:
            raise SearchKeyError(
                "The search-only API key does not exist. Run `quickticket search init-key`.",
            )

        return key.key

    async def key(self, *, spec: SearchKeySpec = DEFAULT_SEARCH_KEY_SPEC) -> None:
        """Create or reconcile the search-only API key.

        Meilisearch generates a key's value from its UID and the master key,
        and it refuses to change a key's permissions after creation. This
        reuses the key with the given UID when its permissions already match,
        recreates it when they do not, and only updates its name and
        description in place.

        :raises SearchKeyError: If the key cannot be provisioned.

        """
        key = await self._read_key(spec.uid)
        if key is not None and not _same_permissions(key, spec):
            log.info("Replacing search-only API key because its permissions changed")
            await self.request.attempt(
                "delete API key",
                lambda: self.request.client.delete_key(spec.uid),
                error=SearchKeyError,
                missing_ok=True,
            )
            key = None

        if key is None:
            if await self._create_key(spec):
                log.info("Provisioned search-only API key (uid=%s)", spec.uid)
                return

            # A concurrent provisioner created the key first, so reconcile
            # against what it wrote instead of replacing it.
            key = await self._read_key(spec.uid)
            if key is None:
                raise SearchKeyError(
                    f"The search-only API key {spec.uid!r} disappeared while provisioning",
                )

        if key.name != spec.name or key.description != spec.description:
            await self.request.attempt(
                "update API key",
                lambda: self.request.client.update_key(
                    KeyUpdate(key=spec.uid, name=spec.name, description=spec.description),
                ),
                error=SearchKeyError,
            )
            log.info("Updated search-only API key metadata (uid=%s)", spec.uid)

        log.info("Search-only API key is up to date (uid=%s)", spec.uid)

    async def indexes(self, *, specs: Sequence[SearchIndexSpec] = SEARCH_INDEX_SPECS) -> None:
        """Create each search index and apply its settings.

        Meilisearch reindexes every document in an index when its searchable,
        filterable, or sortable attributes change, so settings are applied here
        rather than by the tasks that sync individual documents.

        :param specs: The indexes to reconcile.
        :raises SearchIndexError: If an index cannot be provisioned.

        """
        for spec in specs:
            await self._reconcile_index(spec)
            log.info("Search index %s is up to date", spec.uid)

    async def _read_key(self, uid: str) -> Key | None:
        return await self.request.attempt(
            "get API key",
            lambda: self.request.client.get_key(uid),
            error=SearchKeyError,
            missing_ok=True,
        )

    async def _create_key(self, spec: SearchKeySpec) -> bool:
        """Create the key, returning False when a concurrent caller won the race."""
        key = await self.request.attempt(
            "create API key",
            lambda: self.request.client.create_key(spec.to_create()),
            error=SearchKeyError,
            conflict_ok=True,
        )
        return key is not None

    async def _read_index(self, uid: str) -> IndexInfo | None:
        return await self.request.attempt(
            "get index",
            lambda: self.request.client.get_raw_index(uid),
            error=SearchIndexError,
        )

    async def _reconcile_index(self, spec: SearchIndexSpec) -> None:
        info = await self._read_index(spec.uid)
        if info is None:
            created = await self.request.attempt(
                "create index",
                lambda: self.request.client.create_index(
                    spec.uid,
                    spec.primary_key,
                    wait=False,
                ),
                error=SearchIndexError,
                conflict_ok=True,
            )
            if created is not None:
                log.info("Created search index %s", spec.uid)
            else:
                # A concurrent provisioner created the index first, so check
                # what it wrote before applying the settings.
                info = await self._read_index(spec.uid)
                if info is None:
                    raise SearchIndexError(
                        f"Index {spec.uid!r} disappeared while it was provisioned",
                    )

        if info is not None:
            _check_index(info, spec)

        await self.request.submit(
            "update index settings",
            lambda: self.request.client.index(spec.uid).update_settings(spec.settings),
            error=SearchIndexError,
        )


def _same_permissions(key: Key, spec: SearchKeySpec) -> bool:
    return set(key.actions) == set(spec.actions) and set(key.indexes) == set(spec.indexes)


def _check_index(info: IndexInfo, spec: SearchIndexSpec) -> None:
    if info.uid != spec.uid:
        raise SearchIndexError(
            f"Meilisearch returned index {info.uid!r}, expected {spec.uid!r}",
        )

    if info.primary_key != spec.primary_key:
        raise SearchIndexError(
            f"Index {spec.uid!r} has primary key {info.primary_key!r}, "
            f"expected {spec.primary_key!r}. Delete the index to recreate it.",
        )
