"""The SDK boundary under the search seam.

:class:`SearchBackend` is the set of Meilisearch calls
:class:`~quickticket.search.client.SearchClient` sends.
:class:`MeilisearchBackend` implements it over the Meilisearch SDK, and the
tests implement it with a fake, so the seam has two adapters and the SDK stays
behind one module.

The adapter maps the outcomes an operation expects -- a missing key or index, a
concurrent creation -- to values, and raises the three exceptions below for
everything else. The seam decides which of those are worth retrying.

"""

from collections.abc import Awaitable, Callable, Sequence
from types import TracebackType
from typing import Protocol, Self

from meilisearch_python_sdk import AsyncClient
from meilisearch_python_sdk.errors import (
    MeilisearchApiError,
    MeilisearchCommunicationError,
    MeilisearchTimeoutError,
)
from meilisearch_python_sdk.models.client import Key, KeyUpdate
from meilisearch_python_sdk.models.index import IndexInfo
from meilisearch_python_sdk.models.settings import MeilisearchSettings
from meilisearch_python_sdk.types import JsonMapping
from pydantic import ValidationError

from quickticket.search.results import DocumentPage, SearchIndex, SearchKey, TaskStatus
from quickticket.search.specs import SearchKeySpec
from quickticket.settings import SearchSettings

__all__ = (
    "REQUEST_TIMEOUT",
    "MeilisearchBackend",
    "SearchBackend",
    "SearchInvalidResponse",
    "SearchRejected",
    "SearchUnavailable",
)

REQUEST_TIMEOUT = 5
"""The timeout, in seconds, for each request the adapter sends."""


class SearchUnavailable(Exception):
    """Raised when Meilisearch cannot be reached or does not answer in time."""


class SearchRejected(Exception):
    """Raised when Meilisearch rejects a request the operation did not expect."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"{status} {message}")
        self.status = status
        self.message = message


class SearchInvalidResponse(Exception):
    """Raised when a response does not match the model the SDK parses it into."""


class SearchBackend(Protocol):
    """The Meilisearch calls the seam sends.

    Each operation maps the outcome it expects to a value: a missing key or
    index is ``None``, and a concurrent creation is ``None`` or ``False``.
    Everything else raises :class:`SearchRejected`,
    :class:`SearchUnavailable`, or :class:`SearchInvalidResponse`. Whoever
    constructs a backend enters and exits it.

    """

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def get_key(self, uid: str) -> SearchKey | None: ...

    async def create_key(self, spec: SearchKeySpec) -> bool: ...

    async def update_key(
        self,
        uid: str,
        *,
        name: str | None,
        description: str | None,
    ) -> None: ...

    async def delete_key(self, uid: str) -> None: ...

    async def get_index(self, uid: str) -> SearchIndex | None: ...

    async def create_index(
        self,
        uid: str,
        primary_key: str,
        *,
        timeout: float,  # noqa: ASYNC109
    ) -> bool: ...

    async def update_settings(self, uid: str, settings: MeilisearchSettings) -> int: ...

    async def add_documents(self, uid: str, documents: Sequence[JsonMapping]) -> int: ...

    async def delete_document(self, uid: str, document_id: str) -> int | None: ...

    async def delete_documents(self, uid: str, document_ids: Sequence[str]) -> int: ...

    async def get_document_ids(
        self,
        uid: str,
        *,
        primary_key: str,
        offset: int,
        limit: int,
    ) -> DocumentPage: ...

    async def wait_for_task(self, task_uid: int, *, timeout: float) -> TaskStatus: ...  # noqa: ASYNC109


class MeilisearchBackend:
    """The search backend that talks to a Meilisearch instance."""

    def __init__(self, settings: SearchSettings) -> None:
        self._client = AsyncClient(
            str(settings.url),
            settings.master_api_key.get_secret_value(),
            timeout=REQUEST_TIMEOUT,
        )

    async def __aenter__(self) -> Self:
        await self._client.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self._client.__aexit__(exc_type, exc_val, exc_tb)

    async def get_key(self, uid: str) -> SearchKey | None:
        key = await self._send_missing(lambda: self._client.get_key(uid))
        return None if key is None else _search_key(key)

    async def create_key(self, spec: SearchKeySpec) -> bool:
        key = await self._send_conflict(
            lambda: self._client.create_key(spec.to_create()),
        )
        return key is not None

    async def update_key(
        self,
        uid: str,
        *,
        name: str | None,
        description: str | None,
    ) -> None:
        await self._send(
            lambda: self._client.update_key(
                KeyUpdate(key=uid, name=name, description=description),
            ),
        )

    async def delete_key(self, uid: str) -> None:
        await self._send_missing(lambda: self._client.delete_key(uid))

    async def get_index(self, uid: str) -> SearchIndex | None:
        info = await self._send_missing(lambda: self._client.get_raw_index(uid))
        return None if info is None else _search_index(info)

    async def create_index(
        self,
        uid: str,
        primary_key: str,
        *,
        timeout: float,  # noqa: ASYNC109
    ) -> bool:
        # The SDK always waits for the creation task, whatever ``wait`` says, so
        # ``timeout_in_ms`` is the only bound on that wait. It reads the index
        # back afterwards, which is why the value is an AsyncIndex; the seam
        # only needs to know whether it exists.
        index = await self._send_conflict(
            lambda: self._client.create_index(
                uid,
                primary_key,
                timeout_in_ms=int(timeout * 1000),
            ),
        )
        return index is not None

    async def update_settings(self, uid: str, settings: MeilisearchSettings) -> int:
        task = await self._send(
            lambda: self._client.index(uid).update_settings(settings),
        )
        return task.task_uid

    async def add_documents(self, uid: str, documents: Sequence[JsonMapping]) -> int:
        task = await self._send(
            lambda: self._client.index(uid).add_documents(list(documents)),
        )
        return task.task_uid

    async def delete_document(self, uid: str, document_id: str) -> int | None:
        task = await self._send_missing(
            lambda: self._client.index(uid).delete_document(document_id),
        )
        return task.task_uid if task is not None else None

    async def delete_documents(self, uid: str, document_ids: Sequence[str]) -> int:
        task = await self._send(
            lambda: self._client.index(uid).delete_documents(list(document_ids)),
        )
        return task.task_uid

    async def get_document_ids(
        self,
        uid: str,
        *,
        primary_key: str,
        offset: int,
        limit: int,
    ) -> DocumentPage:
        page = await self._send(
            lambda: self._client.index(uid).get_documents(
                fields=[primary_key],
                offset=offset,
                limit=limit,
            ),
        )
        return DocumentPage(
            ids=tuple(str(document[primary_key]) for document in page.results),
            total=page.total,
        )

    async def wait_for_task(self, task_uid: int, *, timeout: float) -> TaskStatus:  # noqa: ASYNC109
        result = await self._send(
            lambda: self._client.wait_for_task(
                task_uid,
                timeout_in_ms=int(timeout * 1000),
            ),
        )
        if result.status == "succeeded":
            return TaskStatus("succeeded")
        if result.status == "canceled":
            return TaskStatus("canceled")

        detail = (result.error or {}).get("message", "unknown error")
        return TaskStatus("failed", detail)

    async def _send[T](self, call: Callable[[], Awaitable[T]]) -> T:
        """Send a call, translating the SDK's failures into the seam's."""
        try:
            return await call()
        except MeilisearchApiError as exc:
            raise SearchRejected(exc.status_code, exc.message) from exc
        except (MeilisearchCommunicationError, MeilisearchTimeoutError) as exc:
            raise SearchUnavailable(str(exc)) from exc
        except ValidationError as exc:
            raise SearchInvalidResponse(str(exc)) from exc

    async def _send_missing[T](self, call: Callable[[], Awaitable[T]]) -> T | None:
        """Send a call where a 404 means the entity does not exist."""
        try:
            return await self._send(call)
        except SearchRejected as exc:
            if exc.status == 404:
                return None
            raise

    async def _send_conflict[T](self, call: Callable[[], Awaitable[T]]) -> T | None:
        """Send a call where a 409 means a concurrent caller already did it."""
        try:
            return await self._send(call)
        except SearchRejected as exc:
            if exc.status == 409:
                return None
            raise


def _search_key(key: Key) -> SearchKey:
    return SearchKey(
        uid=key.uid,
        name=key.name,
        description=key.description,
        actions=tuple(key.actions),
        indexes=tuple(key.indexes),
        value=key.key,
    )


def _search_index(info: IndexInfo) -> SearchIndex:
    return SearchIndex(uid=info.uid, primary_key=info.primary_key)
