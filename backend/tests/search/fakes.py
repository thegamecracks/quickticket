"""An in-memory :class:`SearchBackend` for the tests.

The seam has two adapters: :class:`MeilisearchBackend` for a real instance and
this fake for the tests. Tests script it instead of patching the SDK's HTTP
client, so they cross the seam's interface rather than the SDK's private names.

"""

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from types import TracebackType
from typing import Any, Self, TypedDict, Unpack

from meilisearch_python_sdk.models.settings import MeilisearchSettings
from meilisearch_python_sdk.types import JsonMapping

from quickticket.search.backends import SearchRejected, SearchUnavailable
from quickticket.search.results import DocumentPage, SearchIndex, SearchKey, TaskStatus
from quickticket.search.specs import (
    EVENTS_INDEX_UID,
    SEARCH_KEY_ACTIONS,
    SEARCH_KEY_DESCRIPTION,
    SEARCH_KEY_INDEXES,
    SEARCH_KEY_NAME,
    SEARCH_KEY_UID,
    SearchKeySpec,
)

__all__ = ("FakeSearchBackend", "a_key", "a_provisioned_backend", "an_index")


def a_key(
    *,
    uid: str = SEARCH_KEY_UID,
    name: str | None = SEARCH_KEY_NAME,
    description: str | None = SEARCH_KEY_DESCRIPTION,
    actions: Sequence[str] = SEARCH_KEY_ACTIONS,
    indexes: Sequence[str] = SEARCH_KEY_INDEXES,
    value: str = "search-key",
) -> SearchKey:
    """Build the search-only key, as Meilisearch reports it."""
    return SearchKey(
        uid=uid,
        name=name,
        description=description,
        actions=tuple(actions),
        indexes=tuple(indexes),
        value=value,
    )


def an_index(*, uid: str = EVENTS_INDEX_UID, primary_key: str | None = "id") -> SearchIndex:
    """Build an index, as Meilisearch reports it."""
    return SearchIndex(uid=uid, primary_key=primary_key)


class _FakeSearchBackendParams(TypedDict, total=False):
    keys: dict[str, SearchKey]
    documents: dict[str, dict[str, Any]]
    tasks: dict[int, TaskStatus]
    calls: list[tuple[Any, ...]]
    failures: dict[str, deque[BaseException]]
    hooks: dict[str, Callable[[], None]]


def a_provisioned_backend(**fields: Unpack[_FakeSearchBackendParams]) -> FakeSearchBackend:
    """Build a fake whose events index is provisioned, as `init-indexes` leaves it."""
    return FakeSearchBackend(indexes={EVENTS_INDEX_UID: an_index()}, **fields)


@dataclass
class FakeSearchBackend:
    """A Meilisearch stand-in that records calls and returns scripted results.

    Each operation records itself in :attr:`calls` and then raises the next
    failure queued for it, if any, so tests can script retries without a
    transport.

    """

    keys: dict[str, SearchKey] = field(default_factory=dict)
    indexes: dict[str, SearchIndex] = field(default_factory=dict)
    documents: dict[str, dict[str, Any]] = field(default_factory=dict)
    tasks: dict[int, TaskStatus] = field(default_factory=dict)
    calls: list[tuple[Any, ...]] = field(default_factory=list)
    failures: dict[str, deque[BaseException]] = field(default_factory=dict)
    hooks: dict[str, Callable[[], None]] = field(default_factory=dict)
    _next_task: int = field(default=0, init=False, repr=False)

    def fail_next(self, op: str, exc: BaseException) -> None:
        """Raise ``exc`` the next time ``op`` is called."""
        self.failures.setdefault(op, deque()).append(exc)

    def before(self, op: str, hook: Callable[[], None]) -> None:
        """Run ``hook`` just before the next call to ``op``."""
        self.hooks[op] = hook

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    async def get_key(self, uid: str) -> SearchKey | None:
        self._record("get_key", uid)
        return self.keys.get(uid)

    async def create_key(self, spec: SearchKeySpec) -> bool:
        self._record("create_key", spec)
        if spec.uid in self.keys:
            return False

        self.keys[spec.uid] = a_key(
            uid=spec.uid,
            name=spec.name,
            description=spec.description,
            actions=spec.actions,
            indexes=spec.indexes,
        )
        return True

    async def update_key(
        self,
        uid: str,
        *,
        name: str | None,
        description: str | None,
    ) -> None:
        self._record("update_key", uid, name, description)
        current = self.keys[uid]
        self.keys[uid] = replace(
            current,
            name=name if name is not None else current.name,
            description=description if description is not None else current.description,
        )

    async def delete_key(self, uid: str) -> None:
        self._record("delete_key", uid)
        self.keys.pop(uid, None)

    async def get_index(self, uid: str) -> SearchIndex | None:
        self._record("get_index", uid)
        return self.indexes.get(uid)

    async def create_index(
        self,
        uid: str,
        primary_key: str,
        *,
        timeout: float,  # noqa: ASYNC109
    ) -> bool:
        self._record("create_index", uid, primary_key, timeout)
        if uid in self.indexes:
            return False

        self.indexes[uid] = an_index(uid=uid, primary_key=primary_key)
        return True

    async def update_settings(self, uid: str, settings: MeilisearchSettings) -> int:
        self._record("update_settings", uid, settings)
        self._require_index(uid)
        return self._task()

    async def add_documents(self, uid: str, documents: Sequence[JsonMapping]) -> int:
        self._record("add_documents", uid, list(documents))
        # Meilisearch creates an index from the first document it receives.
        index = self.indexes.setdefault(uid, an_index(uid=uid))
        primary_key = index.primary_key or "id"
        bucket = self.documents.setdefault(uid, {})
        for document in documents:
            bucket[str(document[primary_key])] = dict(document)
        return self._task()

    async def delete_document(self, uid: str, document_id: str) -> int | None:
        self._record("delete_document", uid, document_id)
        self.documents.get(uid, {}).pop(document_id, None)
        return self._task()

    async def delete_documents(self, uid: str, document_ids: Sequence[str]) -> int:
        self._record("delete_documents", uid, list(document_ids))
        bucket = self.documents.get(uid, {})
        for document_id in document_ids:
            bucket.pop(document_id, None)
        return self._task()

    async def get_document_ids(
        self,
        uid: str,
        *,
        primary_key: str,
        offset: int,
        limit: int,
    ) -> DocumentPage:
        self._record("get_document_ids", uid, primary_key, offset, limit)
        ids = list(self.documents.get(uid, {}))
        return DocumentPage(tuple(ids[offset : offset + limit]), total=len(ids))

    async def wait_for_task(self, task_uid: int, *, timeout: float) -> TaskStatus:  # noqa: ASYNC109
        self._record("wait_for_task", task_uid, timeout)
        if timeout <= 0:
            raise SearchUnavailable(f"timeout of {int(timeout * 1000)}ms has exceeded")

        return self.tasks.get(task_uid, TaskStatus("succeeded"))

    def _record(self, op: str, *args: object) -> None:
        self.calls.append((op, *args))
        hook = self.hooks.pop(op, None)
        if hook is not None:
            hook()
        queued = self.failures.get(op)
        if queued:
            raise queued.popleft()

    def _task(self) -> int:
        self._next_task += 1
        return self._next_task

    def _require_index(self, uid: str) -> None:
        if uid not in self.indexes:
            raise SearchRejected(404, "index_not_found")
