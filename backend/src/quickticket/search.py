import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx2
from pydantic import BaseModel, ConfigDict, Field

__all__ = (
    "DEFAULT_SEARCH_KEY_SPEC",
    "SEARCH_KEY_ACTIONS",
    "SEARCH_KEY_DESCRIPTION",
    "SEARCH_KEY_INDEXES",
    "SEARCH_KEY_NAME",
    "SEARCH_KEY_UID",
    "SearchError",
    "SearchKey",
    "SearchKeyError",
    "SearchKeySpec",
    "fetch_search_key",
    "provision_search_key",
)

log = logging.getLogger(__name__)

SEARCH_KEY_UID = "00000000-0000-4000-8000-000000000000"
"""The UID identifying the search-only key managed by QuickTicket.

Meilisearch derives a key's value from its UID and the master key, so a fixed
UID keeps the value stable across restarts and lets every worker share it.

"""

SEARCH_KEY_NAME = "QuickTicket search key"
"""The name of the search-only key managed by QuickTicket."""

SEARCH_KEY_DESCRIPTION = "QuickTicket search-only key"
"""The description of the search-only key managed by QuickTicket."""

SEARCH_KEY_ACTIONS = ("search",)
"""The Meilisearch actions granted to the search-only key."""

SEARCH_KEY_INDEXES = ("events", "venues", "organizations")
"""The indexes the search-only key may search."""


@dataclass(frozen=True, kw_only=True)
class SearchKeySpec:
    """The desired definition of the search-only API key."""

    uid: str = SEARCH_KEY_UID
    """The UID identifying the key."""
    name: str = SEARCH_KEY_NAME
    """The name shown in Meilisearch."""
    description: str = SEARCH_KEY_DESCRIPTION
    """The description shown in Meilisearch."""
    actions: tuple[str, ...] = SEARCH_KEY_ACTIONS
    """The actions the key may perform."""
    indexes: tuple[str, ...] = SEARCH_KEY_INDEXES
    """The indexes the key may access."""


DEFAULT_SEARCH_KEY_SPEC = SearchKeySpec()
"""The search-only key QuickTicket manages."""


class SearchKey(BaseModel):
    """A Meilisearch API key.

    Validated from the responses of `GET /keys/{uid}`, `POST /keys`, and
    `PATCH /keys/{uid}`.

    """

    model_config = ConfigDict(populate_by_name=True)

    uid: str
    key: str
    name: str | None
    description: str | None
    actions: list[str]
    indexes: list[str]
    expires_at: datetime | None = Field(alias="expiresAt")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


class SearchError(RuntimeError):
    """Raised when Meilisearch cannot be reached or rejects a request."""


class SearchKeyError(SearchError):
    """Raised when the search-only API key cannot be provisioned or read."""


class _RetryableSearchError(Exception):
    """Raised internally when provisioning should be retried."""


def _retry[T](
    action: str,
    call: Callable[[], T],
    *,
    error: type[SearchError],
    retry_timeout: float,
    retry_interval: float,
) -> T:
    """Call ``call`` until it succeeds or the retry deadline passes."""
    deadline = time.monotonic() + retry_timeout

    while True:
        try:
            return call()
        except _RetryableSearchError as exc:
            if time.monotonic() >= deadline:
                raise error(f"Timed out {action}: {exc}") from exc

            log.warning("Retrying %s: %s", action, exc)
            time.sleep(retry_interval)


def provision_search_key(
    client: httpx2.Client,
    *,
    spec: SearchKeySpec = DEFAULT_SEARCH_KEY_SPEC,
    retry_timeout: float = 30.0,
    retry_interval: float = 1.0,
) -> str:
    """Create or reconcile the search-only API key.

    Meilisearch generates a key's value from its UID and the master key, and it
    refuses to change a key's permissions after creation. This reuses the key
    with the given UID when its permissions already match, recreates it when
    they do not, and only updates its name and description in place.

    Returns:
        The UID of the search-only key.

    Raises:
        SearchKeyError: If the key cannot be provisioned.

    """
    return _retry(
        "provisioning the search-only API key",
        lambda: _provision_search_key_once(client, spec=spec),
        error=SearchKeyError,
        retry_timeout=retry_timeout,
        retry_interval=retry_interval,
    )


def _provision_search_key_once(
    client: httpx2.Client,
    *,
    spec: SearchKeySpec,
) -> str:
    response = _send(client, "GET", f"/keys/{spec.uid}", error=SearchKeyError)
    if response.status_code == 404:
        _create_key(client, spec=spec)
        return spec.uid

    _check_response(response, "get API key", error=SearchKeyError)
    key = _parse_key(response, expected_uid=spec.uid)

    if set(key.actions) != set(spec.actions) or set(key.indexes) != set(spec.indexes):
        log.info("Replacing search-only API key because its permissions changed")
        delete_response = _send(client, "DELETE", f"/keys/{spec.uid}", error=SearchKeyError)
        if delete_response.status_code != 404:
            _check_response(delete_response, "delete API key", error=SearchKeyError)

        _create_key(client, spec=spec)
        return spec.uid

    if key.name != spec.name or key.description != spec.description:
        patch_response = _send(
            client,
            "PATCH",
            f"/keys/{spec.uid}",
            json={"name": spec.name, "description": spec.description},
            error=SearchKeyError,
        )
        _check_response(patch_response, "update API key", error=SearchKeyError)
        _parse_key(patch_response, expected_uid=spec.uid)
        log.info("Updated search-only API key metadata (uid=%s)", spec.uid)

    log.info("Search-only API key is up to date (uid=%s)", spec.uid)
    return spec.uid


async def fetch_search_key(
    client: httpx2.AsyncClient,
    *,
    url: str,
    master_api_key: str,
    uid: str = SEARCH_KEY_UID,
) -> str:
    """Read the value of the search-only API key.

    Raises:
        SearchKeyError: If the key cannot be read.

    """
    try:
        response = await client.get(
            f"{url.rstrip('/')}/keys/{uid}",
            headers={"Authorization": f"Bearer {master_api_key}"},
        )
    except httpx2.TransportError as exc:
        raise SearchKeyError(f"Meilisearch is unreachable: {exc}") from exc

    _check_response(
        response,
        "get API key",
        error=SearchKeyError,
        missing_message=(
            "The search-only API key does not exist. Run `quickticket search init-key`."
        ),
    )

    return _parse_key(response, expected_uid=uid).key


def _create_key(
    client: httpx2.Client,
    *,
    spec: SearchKeySpec,
) -> None:
    response = _send(
        client,
        "POST",
        "/keys",
        json={
            "uid": spec.uid,
            "name": spec.name,
            "description": spec.description,
            "actions": list(spec.actions),
            "indexes": list(spec.indexes),
            "expiresAt": None,
        },
        error=SearchKeyError,
    )

    if response.status_code == 409:
        raise _RetryableSearchError(
            f"An API key with uid {spec.uid} was created concurrently",
        )

    _check_response(response, "create API key", error=SearchKeyError)
    _parse_key(response, expected_uid=spec.uid)
    log.info("Provisioned search-only API key (uid=%s)", spec.uid)


def _parse_key(response: httpx2.Response, *, expected_uid: str) -> SearchKey:
    try:
        response.raise_for_status()
        key = SearchKey.model_validate_json(response.content)
    except (httpx2.HTTPStatusError, ValueError) as exc:
        raise SearchKeyError(f"Invalid API key response: {exc}") from exc

    if key.uid != expected_uid:
        raise SearchKeyError(
            f"Meilisearch returned API key {key.uid!r}, expected {expected_uid!r}",
        )

    return key


def _send(
    client: httpx2.Client,
    method: str,
    url: str,
    *,
    error: type[SearchError],
    **kwargs: Any,
) -> httpx2.Response:
    try:
        response = client.request(method, url, **kwargs)
    except httpx2.TransportError as exc:
        raise _RetryableSearchError(str(exc)) from exc

    if response.status_code >= 500:
        raise _RetryableSearchError(
            f"Meilisearch returned {response.status_code}: {response.text}",
        )

    return response


def _check_response(
    response: httpx2.Response,
    action: str,
    *,
    error: type[SearchError],
    missing_message: str | None = None,
) -> None:
    if missing_message is not None and response.status_code == 404:
        raise error(missing_message)

    if response.status_code in (401, 403):
        raise error(
            "Meilisearch rejected the master API key. Check BACKEND__SEARCH__MASTER_API_KEY.",
        )

    if response.is_error:
        raise error(f"Failed to {action}: {response.status_code} {response.text}")
