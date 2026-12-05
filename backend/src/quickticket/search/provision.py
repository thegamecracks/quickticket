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
    SearchIndexSpec,
    SearchKeySpec,
)

__all__ = ("SearchProvisioner",)

log = logging.getLogger(__name__)


@dataclass(kw_only=True, repr=False)
class SearchProvisioner:
    """Reads and reconciles the search-only API key and the search indexes."""

    request: SearchRequest

    async def key(self, *, spec: SearchKeySpec = DEFAULT_SEARCH_KEY_SPEC) -> None:
        """Create or reconcile the search-only API key.

        Meilisearch generates a key's value from its UID and the master key,
        and it refuses to change a key's permissions after creation. This
        reuses the key with the given UID when its permissions already match,
        recreates it when they do not, and only updates its name and
        description in place.

        :raises SearchKeyError: If the key cannot be provisioned.

        """
        key = await self.request.find_key(spec.uid)
        if key is not None and not _same_permissions(key, spec):
            log.info("Replacing search-only API key because its permissions changed")
            await self.request.delete_key(spec.uid)
            key = None

        if key is None:
            if await self.request.create_key(spec.to_create()):
                log.info("Provisioned search-only API key (uid=%s)", spec.uid)
                return

            # A concurrent provisioner created the key first, so reconcile
            # against what it wrote instead of replacing it.
            key = await self.request.find_key(spec.uid)
            if key is None:
                raise SearchKeyError(
                    f"The search-only API key {spec.uid!r} disappeared while provisioning",
                )

        if key.name != spec.name or key.description != spec.description:
            await self.request.update_key(
                KeyUpdate(key=spec.uid, name=spec.name, description=spec.description),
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

    async def _reconcile_index(self, spec: SearchIndexSpec) -> None:
        info = await self.request.find_index(spec.uid)
        if info is None:
            if await self.request.create_index(spec.uid, spec.primary_key):
                log.info("Created search index %s", spec.uid)
            else:
                # A concurrent provisioner created the index first, so check
                # what it wrote before applying the settings.
                info = await self.request.find_index(spec.uid)
                if info is None:
                    raise SearchIndexError(
                        f"Index {spec.uid!r} disappeared while it was provisioned",
                    )

        if info is not None:
            _check_index(info, spec)

        await self.request.apply_settings(spec.uid, spec.settings)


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
