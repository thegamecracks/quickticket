"""Assertions for HTTP responses shared across the test suite."""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from httpx2 import AsyncClient, Response

__all__ = (
    "assert_keyset_walk",
    "assert_validation_error",
)


async def assert_keyset_walk(
    client: AsyncClient,
    url: str,
    *,
    expected_ids: Sequence[UUID | str],
    limit: int,
    params: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Walk every page of a keyset-paginated endpoint, treating next as opaque.

    Returns the collected items in the order the endpoint returned them.
    """
    expected_ids = [str(expected_id) for expected_id in expected_ids]
    total = len(expected_ids)
    query = dict(params or {})
    next_key: str | None = None
    collected: list[dict[str, Any]] = []
    pages = 0

    while True:
        request_params = {**query, "limit": str(limit)}
        if next_key is not None:
            request_params["next"] = next_key

        response = await client.get(url, params=request_params)
        assert response.status_code == 200
        data = response.json()
        pages += 1

        assert set(data) == {"items", "next", "total"}
        # total reflects the filters, not the remaining items in the page set
        assert data["total"] == total
        collected.extend(data["items"])

        if data["next"] is None:
            break

        # A non-final page must be full.
        assert len(data["items"]) == limit
        next_key = data["next"]

    # A full final page yields one extra, empty page.
    assert pages == total // limit + 1

    ids = [item["id"] for item in collected]
    assert len(ids) == len(set(ids))
    assert ids == expected_ids
    return collected


def assert_validation_error(
    response: Response,
    *,
    loc: Sequence[str],
    error_type: str,
    msg_contains: str,
) -> None:
    """Assert a 422 whose detail includes an error for the given location."""
    assert response.status_code == 422
    errors = response.json()["detail"]
    assert any(
        error["loc"] == list(loc) and error["type"] == error_type and msg_contains in error["msg"]
        for error in errors
    ), errors
