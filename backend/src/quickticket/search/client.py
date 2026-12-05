"""One seam for every operation QuickTicket sends to Meilisearch.

:class:`SearchClient` owns the operations QuickTicket sends: reading and
reconciling the search-only key, provisioning indexes, and writing and pruning
documents. Each operation maps the outcomes it expects (a missing key or a
concurrent creation) to a value, so callers never see status codes. The seam
also retries transient failures until a deadline, waits for the tasks a call
enqueues, and translates what is left into :class:`SearchError`. Retrying is
therefore a property of the seam rather than of whether a caller remembered to
wrap itself.

The Meilisearch calls themselves go through
:class:`~quickticket.search._backends.SearchBackend`, whose SDK adapter and test
fake both implement the same interface.

"""

import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Self

import anyio
from meilisearch_python_sdk.models.settings import MeilisearchSettings
from meilisearch_python_sdk.types import JsonMapping

from quickticket.search._backends import (
    MeilisearchBackend,
    SearchBackend,
    SearchInvalidResponse,
    SearchRejected,
    SearchUnavailable,
)
from quickticket.search.results import DocumentPage, SearchIndex, SearchKey
from quickticket.search.specs import SearchKeySpec
from quickticket.settings import SearchSettings

__all__ = (
    "NO_RETRY",
    "RETRY_DEADLINE",
    "RETRY_INTERVAL",
    "RetryPolicy",
    "SearchClient",
    "SearchDocumentError",
    "SearchError",
    "SearchIndexError",
    "SearchKeyError",
)

log = logging.getLogger(__name__)

RETRY_DEADLINE = 60.0
"""How long an operation may spend retrying and waiting for a task, in seconds."""

RETRY_INTERVAL = 1.0
"""How long to sleep between retries, in seconds, capped by what the deadline has left."""


class SearchError(RuntimeError):
    """Raised when Meilisearch cannot be reached or rejects a request."""


class SearchKeyError(SearchError):
    """Raised when the search-only API key cannot be provisioned or read."""


class SearchIndexError(SearchError):
    """Raised when a search index is missing or cannot be provisioned."""


class SearchDocumentError(SearchError):
    """Raised when an event document cannot be written or deleted."""


@dataclass(frozen=True, kw_only=True)
class RetryPolicy:
    """How long and how often a request keeps being retried."""

    deadline: float
    """The time to keep retrying a transient failure for, in seconds."""
    interval: float
    """The time to sleep between attempts, in seconds."""
    retries: int | None = None
    """How many times to retry after the first attempt, or None to retry until the deadline."""


NO_RETRY = RetryPolicy(deadline=RETRY_DEADLINE, interval=0, retries=0)
"""A policy that translates the first failure instead of retrying it.

The deadline still applies: a write that is not retried still gets one wait
for its task.

"""


class SearchClient:
    """An authenticated connection to Meilisearch, and the policy over it.

    Sends its operations through a :class:`SearchBackend`, which attaches the
    master key itself, so callers never handle the secret. Every backend owns an
    HTTP client, so it must be closed: use :meth:`open` wherever one is built
    and discarded.

    """

    def __init__(self, backend: SearchBackend, retry: RetryPolicy) -> None:
        self._backend = backend
        self._retry = retry

    @classmethod
    @asynccontextmanager
    async def open(
        cls,
        settings: SearchSettings,
        *,
        retry: RetryPolicy | None = None,
    ) -> AsyncGenerator[Self]:
        """Open a seam for the configured Meilisearch instance.

        :param settings: The settings identifying the instance.
        :param retry:
            How long to keep retrying a request. Defaults to
            :data:`RETRY_DEADLINE`; pass :data:`NO_RETRY` for requests that
            must fail fast, such as the search key a request depends on.

        """
        async with MeilisearchBackend(settings) as backend:
            yield cls(
                backend=backend,
                retry=retry
                if retry is not None
                else RetryPolicy(deadline=RETRY_DEADLINE, interval=RETRY_INTERVAL),
            )

    async def find_key(self, uid: str) -> SearchKey | None:
        """Read a key, or return None when it does not exist.

        :param uid: The UID of the key to read.
        :returns: The key, or None when Meilisearch does not have it.
        :raises SearchKeyError: If the key cannot be read.

        """
        return await self._attempt(
            "get API key",
            lambda: self._backend.get_key(uid),
            error=SearchKeyError,
        )

    async def read_key(self, uid: str) -> str:
        """Read the value of the search-only API key.

        :param uid: The UID of the key to read.
        :returns: The key's secret value.
        :raises SearchKeyError: If the key does not exist or cannot be read.

        """
        key = await self.find_key(uid)
        if key is None:
            raise SearchKeyError(
                "The search-only API key does not exist. Run `quickticket search init-key`.",
            )

        return key.value

    async def create_key(self, spec: SearchKeySpec) -> bool:
        """Create a key, adopting one a concurrent caller already created.

        :param spec: The key to create.
        :returns: True if this call created the key, False if it already existed.
        :raises SearchKeyError: If the key cannot be created.

        """
        return await self._attempt(
            "create API key",
            lambda: self._backend.create_key(spec),
            error=SearchKeyError,
        )

    async def update_key(
        self,
        uid: str,
        *,
        name: str | None,
        description: str | None,
    ) -> None:
        """Update a key's name and description.

        :param uid: The UID of the key to update.
        :param name: The new name.
        :param description: The new description.
        :raises SearchKeyError: If the key cannot be updated.

        """
        await self._attempt(
            "update API key",
            lambda: self._backend.update_key(uid, name=name, description=description),
            error=SearchKeyError,
        )

    async def delete_key(self, uid: str) -> None:
        """Delete a key, if it exists.

        :param uid: The UID of the key to delete.
        :raises SearchKeyError: If the key cannot be deleted.

        """
        await self._attempt(
            "delete API key",
            lambda: self._backend.delete_key(uid),
            error=SearchKeyError,
        )

    async def find_index(self, uid: str) -> SearchIndex | None:
        """Read an index, or return None when it does not exist.

        :param uid: The UID of the index to read.
        :returns: The index, or None when Meilisearch does not have it.
        :raises SearchIndexError: If the index cannot be read.

        """
        return await self._attempt(
            "get index",
            lambda: self._backend.get_index(uid),
            error=SearchIndexError,
        )

    async def create_index(self, uid: str, primary_key: str) -> bool:
        """Create an index, adopting one a concurrent caller already created.

        Creating an index is a task like any other, and the SDK waits for it
        before returning. That wait shares the operation's budget, so a stalled
        task queue fails within the retry deadline instead of hanging the
        command that provisions it.

        :param uid: The UID of the index to create.
        :param primary_key: The document attribute used as the primary key.
        :returns: True if the attempt that succeeded created the index, False if
            it already existed.
        :raises SearchIndexError: If the index cannot be created.

        """
        deadline = time.monotonic() + self._retry.deadline
        return await self._attempt(
            "create index",
            lambda: self._backend.create_index(
                uid,
                primary_key,
                timeout=deadline - time.monotonic(),
            ),
            error=SearchIndexError,
            deadline=deadline,
        )

    async def apply_settings(self, uid: str, settings: MeilisearchSettings) -> None:
        """Apply an index's settings and wait for the reindex it triggers.

        :param uid: The UID of the index to update.
        :param settings: The settings to apply.
        :raises SearchIndexError: If the settings cannot be applied.

        """
        await self._submit(
            "update index settings",
            lambda: self._backend.update_settings(uid, settings),
            error=SearchIndexError,
        )

    async def write_documents(self, uid: str, documents: Sequence[JsonMapping]) -> None:
        """Add or replace a batch of documents in an index.

        :param uid: The UID of the index to write to.
        :param documents: The documents to write.
        :raises SearchDocumentError: If Meilisearch rejects the documents or their task fails.

        """
        await self._submit(
            "index documents",
            lambda: self._backend.add_documents(uid, documents),
            error=SearchDocumentError,
        )

    async def delete_document(self, uid: str, document_id: str) -> None:
        """Remove a document, if it exists.

        :param uid: The UID of the index to delete from.
        :param document_id: The ID of the document to remove.
        :raises SearchDocumentError: If Meilisearch rejects the deletion.

        """
        await self._submit(
            "delete document",
            lambda: self._backend.delete_document(uid, document_id),
            error=SearchDocumentError,
        )

    async def delete_documents(self, uid: str, document_ids: Sequence[str]) -> None:
        """Remove a batch of documents from an index.

        :param uid: The UID of the index to delete from.
        :param document_ids: The IDs of the documents to remove.
        :raises SearchDocumentError: If Meilisearch rejects the deletion or its task fails.

        """
        await self._submit(
            "delete documents",
            lambda: self._backend.delete_documents(uid, document_ids),
            error=SearchDocumentError,
        )

    async def read_document_ids(
        self,
        uid: str,
        *,
        primary_key: str,
        offset: int,
        limit: int,
    ) -> DocumentPage:
        """Read a page of an index's documents, carrying only their primary key.

        :param uid: The UID of the index to read.
        :param primary_key: The document attribute holding the primary key.
        :param offset: The number of documents to skip.
        :param limit: The maximum number of documents to return.
        :returns: The page of document IDs, and how many the index holds.
        :raises SearchDocumentError: If Meilisearch rejects the request.

        """
        return await self._attempt(
            "list documents",
            lambda: self._backend.get_document_ids(
                uid,
                primary_key=primary_key,
                offset=offset,
                limit=limit,
            ),
            error=SearchDocumentError,
        )

    async def _attempt[T](
        self,
        action: str,
        call: Callable[[], Awaitable[T]],
        *,
        error: type[SearchError] = SearchError,
        deadline: float | None = None,
    ) -> T:
        """Call Meilisearch until it succeeds, the retries run out, or the deadline passes.

        The call is a thunk rather than a coroutine because a failed attempt is
        retried, and a coroutine cannot be awaited twice.

        :param action: What the call does, for error messages and logs.
        :param call: The request to send, re-invoked for each attempt.
        :param error: The error class to raise when the call fails.
        :param deadline: The monotonic time to stop retrying by. Defaults to a
            fresh retry deadline, which is what a single call wants; a caller
            that also waits for a task passes the deadline it shares with it.
        :returns: The call's result.
        :raises error: If the call fails permanently or runs out of retries.

        """
        if deadline is None:
            deadline = time.monotonic() + self._retry.deadline
        attempts = 0

        while True:
            attempts += 1
            try:
                return await call()
            except SearchRejected as exc:
                failure = _translate(exc, action, error=error)
                if not _is_transient(exc):
                    raise failure from exc
                cause: BaseException | None = exc
            except SearchUnavailable as exc:
                failure = error(f"Failed to {action}: {exc}")
                cause = exc
            except SearchInvalidResponse as exc:
                raise error(f"Invalid response from Meilisearch: {exc}") from exc

            out_of_retries = self._retry.retries is not None and attempts > self._retry.retries
            if out_of_retries or time.monotonic() >= deadline:
                if attempts == 1:
                    raise failure from cause
                raise error(f"{failure} (after {attempts} attempts)") from failure

            log.warning("Retrying %s: %s", action, failure)
            await anyio.sleep(
                min(self._retry.interval, max(deadline - time.monotonic(), 0)),
            )

    async def _submit(
        self,
        action: str,
        call: Callable[[], Awaitable[int | None]],
        *,
        error: type[SearchError] = SearchError,
    ) -> None:
        """Send a call that enqueues a task, and wait for the task to finish.

        Waiting is part of the seam so that no caller can enqueue work and
        report success without knowing whether Meilisearch accepted it.

        The call must be idempotent: a transient failure of the enqueue re-runs
        it, and Meilisearch may have applied the request before the connection
        dropped. A failure while waiting retries the wait alone, because the
        task already enqueued is the one being waited on.

        The enqueue and the wait share one deadline, so a call never blocks for
        longer than the retry deadline. Each wait attempt asks for what is left
        of it, which means a wait that runs out of time is not retried: there is
        nothing left to retry it with.

        :param action: What the call does, for error messages and logs.
        :param call: The request to send, re-invoked for each attempt. It
            returns the task's UID, or None when there is nothing to wait for.
        :param error: The error class to raise when the call or its task fails.
        :raises error: If the call fails or its task fails, is canceled, or
            runs out of retries.

        """
        deadline = time.monotonic() + self._retry.deadline
        task_uid = await self._attempt(action, call, error=error, deadline=deadline)
        if task_uid is None:
            return

        if deadline - time.monotonic() <= 0:
            raise error(
                f"Failed to {action}: the retry budget ran out before its task finished",
            )

        status = await self._attempt(
            f"wait for {action}",
            lambda: self._backend.wait_for_task(
                task_uid,
                timeout=deadline - time.monotonic(),
            ),
            error=error,
            deadline=deadline,
        )

        if status.status == "failed":
            raise error(f"Failed to {action}: {status.detail or 'unknown error'}")
        if status.status == "canceled":
            raise error(f"Failed to {action}: the task was canceled")


def _is_transient(exc: SearchRejected) -> bool:
    """Return whether a rejected request is worth sending again.

    A 409 is not: it means a concurrent caller already did the work, which the
    backend maps to a value for the creations that expect it, and resending
    cannot. A 429 is: the task queue is full, and the request will fit later.

    """
    return exc.status >= 500 or exc.status == 429


def _translate(
    exc: SearchRejected,
    action: str,
    *,
    error: type[SearchError],
) -> SearchError:
    """Map a rejected request to the error the caller expects."""
    if exc.status in (401, 403):
        return error(
            "Meilisearch rejected the master API key. Check BACKEND__SEARCH__MASTER_API_KEY.",
        )

    return error(f"Failed to {action}: {exc.status} {exc.message}")
