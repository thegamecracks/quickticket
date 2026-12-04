"""One seam for every request sent to Meilisearch.

:class:`SearchRequest` classifies the SDK's failures, retries the transient
ones until a deadline, waits for the tasks a call enqueues, and translates what
is left into :class:`SearchError`. Retrying is therefore a property of the seam
rather than of whether a caller remembered to wrap itself.

"""

import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Self

import anyio
from meilisearch_python_sdk import AsyncClient
from meilisearch_python_sdk.errors import (
    MeilisearchApiError,
    MeilisearchCommunicationError,
    MeilisearchTimeoutError,
)
from meilisearch_python_sdk.models.task import TaskInfo, TaskResult
from pydantic import ValidationError

from quickticket.settings import SearchSettings

__all__ = (
    "NO_RETRY",
    "REQUEST_TIMEOUT",
    "RETRY_DEADLINE",
    "RETRY_INTERVAL",
    "TASK_TIMEOUT",
    "RetryPolicy",
    "SearchError",
    "SearchIndexError",
    "SearchKeyError",
    "SearchRequest",
)

log = logging.getLogger(__name__)

REQUEST_TIMEOUT = 5
"""The timeout, in seconds, for each request the seam sends."""

TASK_TIMEOUT = 60.0
"""How long to wait for an enqueued Meilisearch task, in seconds."""

RETRY_DEADLINE = 30.0
"""How long a request keeps being retried, in seconds."""

RETRY_INTERVAL = 1.0
"""How long to sleep between retries, in seconds."""


class SearchError(RuntimeError):
    """Raised when Meilisearch cannot be reached or rejects a request."""


class SearchKeyError(SearchError):
    """Raised when the search-only API key cannot be provisioned or read."""


class SearchIndexError(SearchError):
    """Raised when a search index cannot be provisioned."""


@dataclass(frozen=True, kw_only=True)
class RetryPolicy:
    """How long a request keeps being retried, and how long it sleeps in between."""

    deadline: float
    """The time to keep retrying a transient failure for, in seconds."""
    interval: float
    """The time to sleep between attempts, in seconds."""


NO_RETRY = RetryPolicy(deadline=0, interval=0)
"""A policy that translates the first failure instead of retrying it."""


@dataclass(kw_only=True, repr=False)
class SearchRequest:
    """An authenticated connection to Meilisearch, and the policy over it.

    Wraps the SDK's client, which attaches the master key itself, so callers
    never handle the secret. Every instance owns an HTTP client, so it must be
    closed: use :meth:`open` wherever one is built and discarded.

    """

    client: AsyncClient
    retry: RetryPolicy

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
        client = AsyncClient(
            str(settings.url),
            settings.master_api_key.get_secret_value(),
            timeout=REQUEST_TIMEOUT,
        )
        try:
            yield cls(
                client=client,
                retry=retry
                if retry is not None
                else RetryPolicy(deadline=RETRY_DEADLINE, interval=RETRY_INTERVAL),
            )
        finally:
            await client.aclose()

    async def attempt[T](
        self,
        action: str,
        call: Callable[[], Awaitable[T]],
        *,
        error: type[SearchError] = SearchError,
        missing_ok: bool = False,
        conflict_ok: bool = False,
    ) -> T | None:
        """Call Meilisearch until it succeeds or the retry deadline passes.

        The call is a thunk rather than a coroutine because a failed attempt is
        retried, and a coroutine cannot be awaited twice.

        :param action: What the call does, for error messages and logs.
        :param call: The request to send, re-invoked for each attempt.
        :param error: The error class to raise when the call fails.
        :param missing_ok:
            If True, a 404 returns ``None`` instead of raising, for calls that
            probe for something that may not exist yet.
        :param conflict_ok:
            If True, a 409 returns ``None`` instead of raising, for creations
            that a concurrent caller may have already done.
        :returns:
            The call's result, or ``None`` when ``missing_ok`` or
            ``conflict_ok`` is set and Meilisearch reports that outcome.
        :raises error: If the call fails permanently or runs out of retries.

        """
        deadline = time.monotonic() + self.retry.deadline
        attempts = 0

        while True:
            attempts += 1
            try:
                return await call()
            except MeilisearchApiError as exc:
                if exc.status_code == 404 and missing_ok:
                    return None
                if exc.status_code == 409 and conflict_ok:
                    return None

                failure = _translate(exc, action, error=error)
                if not _is_transient(exc):
                    raise failure from exc
                cause: BaseException | None = exc
            except (MeilisearchCommunicationError, MeilisearchTimeoutError) as exc:
                failure = error(f"Failed to {action}: {exc}")
                cause = exc
            except ValidationError as exc:
                raise error(f"Invalid response from Meilisearch: {exc}") from exc

            if time.monotonic() >= deadline:
                if attempts == 1:
                    raise failure from cause
                raise error(f"{failure} (after {attempts} attempts)") from failure

            log.warning("Retrying %s: %s", action, failure)
            await anyio.sleep(self.retry.interval)

    async def submit(
        self,
        action: str,
        call: Callable[[], Awaitable[TaskInfo]],
        *,
        error: type[SearchError] = SearchError,
        missing_ok: bool = False,
    ) -> None:
        """Send a call that enqueues a task, and wait for the task to finish.

        Waiting is part of the seam so that no caller can enqueue work and
        report success without knowing whether Meilisearch accepted it.

        The call must be idempotent: a transient failure of the enqueue re-runs
        it, and Meilisearch may have applied the request before the connection
        dropped. A failure while waiting retries the wait alone, because the
        task already enqueued is the one being waited on.

        :param action: What the call does, for error messages and logs.
        :param call: The request to send, re-invoked for each attempt.
        :param error: The error class to raise when the call or its task fails.
        :param missing_ok:
            If True, a 404 returns without enqueueing a task, for deletions
            that may already have happened.
        :raises error: If the call fails or its task fails, is canceled, or
            runs out of retries.

        """
        task = await self.attempt(action, call, error=error, missing_ok=missing_ok)
        if task is None:
            return

        result = await self.attempt(
            f"wait for {action}",
            lambda: self.client.wait_for_task(
                task.task_uid,
                timeout_in_ms=_milliseconds(TASK_TIMEOUT),
            ),
            error=error,
        )
        assert isinstance(result, TaskResult)

        if result.status == "failed":
            detail = (result.error or {}).get("message", "unknown error")
            raise error(f"Failed to {action}: {detail}")
        if result.status == "canceled":
            raise error(f"Failed to {action}: the task was canceled")


def _milliseconds(seconds: float) -> int:
    return int(seconds * 1000)


def _is_transient(exc: MeilisearchApiError) -> bool:
    """Return whether a rejected request is worth sending again.

    A 409 is not: it means a concurrent caller already did the work, which a
    policy resolves by reading the entity again (``conflict_ok``), and resending
    cannot. A 429 is: the task queue is full, and the request will fit later.

    """
    return exc.status_code >= 500 or exc.status_code == 429


def _translate(
    exc: MeilisearchApiError,
    action: str,
    *,
    error: type[SearchError],
) -> SearchError:
    """Map a rejected request to the error the caller expects."""
    if exc.status_code in (401, 403):
        return error(
            "Meilisearch rejected the master API key. Check BACKEND__SEARCH__MASTER_API_KEY.",
        )

    return error(f"Failed to {action}: {exc.status_code} {exc.message}")
