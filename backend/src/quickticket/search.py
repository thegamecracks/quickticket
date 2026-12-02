import logging
import time
from collections.abc import Sequence
from typing import Any, cast

import httpx2

__all__ = (
    "SEARCH_KEY_ACTIONS",
    "SEARCH_KEY_DESCRIPTION",
    "SEARCH_KEY_INDEXES",
    "SEARCH_KEY_NAME",
    "SEARCH_KEY_UID",
    "SearchKeyError",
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


class SearchKeyError(RuntimeError):
    """Raised when the search-only API key cannot be provisioned."""


class _RetryableSearchKeyError(Exception):
    """Raised internally when provisioning should be retried."""


def provision_search_key(
    client: httpx2.Client,
    *,
    uid: str = SEARCH_KEY_UID,
    name: str = SEARCH_KEY_NAME,
    description: str = SEARCH_KEY_DESCRIPTION,
    actions: Sequence[str] = SEARCH_KEY_ACTIONS,
    indexes: Sequence[str] = SEARCH_KEY_INDEXES,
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
    deadline = time.monotonic() + retry_timeout

    while True:
        try:
            return _provision_search_key_once(
                client,
                uid=uid,
                name=name,
                description=description,
                actions=actions,
                indexes=indexes,
            )
        except _RetryableSearchKeyError as exc:
            if time.monotonic() >= deadline:
                raise SearchKeyError(
                    f"Timed out provisioning the search-only API key: {exc}",
                ) from exc

            log.warning("Retrying search-only API key provisioning: %s", exc)
            time.sleep(retry_interval)


def _provision_search_key_once(
    client: httpx2.Client,
    *,
    uid: str,
    name: str,
    description: str,
    actions: Sequence[str],
    indexes: Sequence[str],
) -> str:
    response = _send(client, "GET", f"/keys/{uid}")
    if response.status_code == 404:
        _create_key(
            client,
            uid=uid,
            name=name,
            description=description,
            actions=actions,
            indexes=indexes,
        )
        return uid

    _raise_for_status(response, "get API key")
    key = cast("dict[str, Any]", response.json())

    if set(key.get("actions", ())) != set(actions) or set(key.get("indexes", ())) != set(
        indexes,
    ):
        log.info("Replacing search-only API key because its permissions changed")
        delete_response = _send(client, "DELETE", f"/keys/{uid}")
        if delete_response.status_code != 404:
            _raise_for_status(delete_response, "delete API key")

        _create_key(
            client,
            uid=uid,
            name=name,
            description=description,
            actions=actions,
            indexes=indexes,
        )
        return uid

    if key.get("name") != name or key.get("description") != description:
        patch_response = _send(
            client,
            "PATCH",
            f"/keys/{uid}",
            json={"name": name, "description": description},
        )
        _raise_for_status(patch_response, "update API key")
        log.info("Updated search-only API key metadata (uid=%s)", uid)

    log.info("Search-only API key is up to date (uid=%s)", uid)
    return uid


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

    if response.status_code == 404:
        raise SearchKeyError(
            "The search-only API key does not exist. Run `quickticket search init-key`.",
        )

    if response.status_code in (401, 403):
        raise SearchKeyError(
            "Meilisearch rejected the master API key. Check BACKEND__SEARCH__MASTER_API_KEY.",
        )

    if response.is_error:
        raise SearchKeyError(
            f"Failed to get API key: {response.status_code} {response.text}",
        )

    data = cast("dict[str, Any]", response.json())
    return str(data["key"])


def _create_key(
    client: httpx2.Client,
    *,
    uid: str,
    name: str,
    description: str,
    actions: Sequence[str],
    indexes: Sequence[str],
) -> None:
    response = _send(
        client,
        "POST",
        "/keys",
        json={
            "uid": uid,
            "name": name,
            "description": description,
            "actions": list(actions),
            "indexes": list(indexes),
            "expiresAt": None,
        },
    )

    if response.status_code == 409:
        raise _RetryableSearchKeyError(
            f"An API key with uid {uid} was created concurrently",
        )

    _raise_for_status(response, "create API key")
    log.info("Provisioned search-only API key (uid=%s)", uid)


def _send(
    client: httpx2.Client,
    method: str,
    url: str,
    **kwargs: Any,
) -> httpx2.Response:
    try:
        response = client.request(method, url, **kwargs)
    except httpx2.TransportError as exc:
        raise _RetryableSearchKeyError(str(exc)) from exc

    if response.status_code >= 500:
        raise _RetryableSearchKeyError(
            f"Meilisearch returned {response.status_code}: {response.text}",
        )

    return response


def _raise_for_status(response: httpx2.Response, action: str) -> None:
    if response.status_code in (401, 403):
        raise SearchKeyError(
            "Meilisearch rejected the master API key. Check BACKEND__SEARCH__MASTER_API_KEY.",
        )

    if response.is_error:
        raise SearchKeyError(
            f"Failed to {action}: {response.status_code} {response.text}",
        )
