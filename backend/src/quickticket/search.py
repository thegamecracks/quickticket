import logging
import time
from collections.abc import Sequence
from typing import Any, cast

import httpx2

__all__ = (
    "SEARCH_KEY_ACTIONS",
    "SEARCH_KEY_COLLECTIONS",
    "SEARCH_KEY_DESCRIPTION",
    "SearchKeyError",
    "provision_search_key",
)

log = logging.getLogger(__name__)

SEARCH_KEY_DESCRIPTION = "QuickTicket search-only key"
"""The description used to identify the search-only key managed by QuickTicket."""

SEARCH_KEY_ACTIONS = ("documents:search",)
"""The Typesense actions granted to the search-only key."""

SEARCH_KEY_COLLECTIONS = ("events", "venues", "organizations")
"""The collections the search-only key may search."""


class SearchKeyError(RuntimeError):
    """Raised when the search-only API key cannot be provisioned."""


class _RetryableSearchKeyError(Exception):
    """Raised internally when provisioning should be retried."""


def provision_search_key(
    client: httpx2.Client,
    *,
    api_key: str,
    description: str = SEARCH_KEY_DESCRIPTION,
    actions: Sequence[str] = SEARCH_KEY_ACTIONS,
    collections: Sequence[str] = SEARCH_KEY_COLLECTIONS,
    retry_timeout: float = 30.0,
    retry_interval: float = 1.0,
) -> int:
    """Create the search-only API key, replacing any key with the same description.

    Typesense's keys API has no upsert operation, so this deletes the keys
    managed by QuickTicket before creating a fresh one. This also rotates the
    key when the configured value changes.

    Returns:
        The ID of the newly created key.

    Raises:
        SearchKeyError: If the key cannot be provisioned.

    """
    deadline = time.monotonic() + retry_timeout

    while True:
        try:
            return _provision_search_key_once(
                client,
                api_key=api_key,
                description=description,
                actions=actions,
                collections=collections,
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
    api_key: str,
    description: str,
    actions: Sequence[str],
    collections: Sequence[str],
) -> int:
    response = _send(client, "GET", "/keys")
    _raise_for_status(response, "list API keys")
    keys = cast("dict[str, Any]", response.json()).get("keys", [])

    for key in keys:
        if key.get("description") != description:
            continue

        key_id = key["id"]
        delete_response = _send(client, "DELETE", f"/keys/{key_id}")
        if delete_response.status_code == 404:
            continue

        _raise_for_status(delete_response, "delete API key")
        log.info("Deleted existing search-only API key (id=%s)", key_id)

    response = _send(
        client,
        "POST",
        "/keys",
        json={
            "description": description,
            "actions": list(actions),
            "collections": list(collections),
            "value": api_key,
        },
    )

    if response.status_code == 409:
        raise SearchKeyError(_describe_conflict(client, api_key))

    _raise_for_status(response, "create API key")
    data = cast("dict[str, Any]", response.json())
    key_id = int(data["id"])
    log.info("Provisioned search-only API key (id=%s, prefix=%s)", key_id, api_key[:4])
    return key_id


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
            f"Typesense returned {response.status_code}: {response.text}",
        )

    return response


def _raise_for_status(response: httpx2.Response, action: str) -> None:
    if response.status_code in (401, 403):
        raise SearchKeyError(
            "Typesense rejected the admin API key. Check BACKEND__SEARCH__ADMIN_API_KEY.",
        )

    if response.is_error:
        raise SearchKeyError(
            f"Failed to {action}: {response.status_code} {response.text}",
        )


def _describe_conflict(client: httpx2.Client, api_key: str) -> str:
    prefix = api_key[:4]
    try:
        response = _send(client, "GET", "/keys")
        keys = (
            cast("dict[str, Any]", response.json()).get("keys", [])
            if response.status_code == 200
            else []
        )
    except _RetryableSearchKeyError, SearchKeyError:
        keys = []

    conflicts = [key for key in keys if key.get("value_prefix") == prefix]
    if not conflicts:
        return (
            "An API key with this value already exists under a different "
            "description. Delete it or choose a different value."
        )

    details = ", ".join(
        f"id={key.get('id')} description={key.get('description')!r}" for key in conflicts
    )
    return (
        "An API key with this value already exists under a different "
        f"description ({details}). Delete it or choose a different value."
    )
