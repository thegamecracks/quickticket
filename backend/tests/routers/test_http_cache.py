"""Tests for the cache policy of user-invariant read routes.

These routes serve the same body to every caller, so the only question is how
long a client may reuse it. A shared cache must still never store them: every
API response can carry a refreshed session cookie, so the directives are
``private`` and the app-wide test below pins that.

"""

from fastapi import FastAPI
from httpx2 import AsyncClient

from tests.dataset import Dataset
from tests.fixtures.auth import AuthController
from tests.fixtures.dataset import DatasetLoader

LIST_POLICY = "private, max-age=15, stale-while-revalidate=45"
COUNTER_POLICY = "private, max-age=10"


def read_paths(dataset: Dataset) -> list[tuple[str, str]]:
    """Pair each user-invariant read route with the policy it must serve."""
    event = dataset.events[0]
    venue = dataset.venues[0]
    organization = dataset.organizations[0]
    return [
        ("/api/events", LIST_POLICY),
        (f"/api/events/{event.id}", LIST_POLICY),
        (f"/api/events/{event.id}/tickets-sold", COUNTER_POLICY),
        ("/api/venues", LIST_POLICY),
        (f"/api/venues/{venue.id}", LIST_POLICY),
        ("/api/organizations", LIST_POLICY),
        (f"/api/organizations/{organization.id}", LIST_POLICY),
    ]


async def test_read_routes_declare_their_freshness(
    client: AsyncClient,
    dataset_loader: DatasetLoader,
) -> None:
    await dataset_loader.load()

    for path, expected in read_paths(dataset_loader.dataset):
        response = await client.get(path)
        assert response.status_code == 200, path
        assert response.headers.get_list("Cache-Control") == [expected], path


async def test_read_routes_serve_the_same_body_to_every_caller(
    client: AsyncClient,
    auth: AuthController,
    dataset_loader: DatasetLoader,
) -> None:
    # The freshness policy is only safe while the body is user-invariant, so a
    # route that starts returning caller-specific fields has to switch to
    # no-store.
    await dataset_loader.load()
    signed_in_user = auth.user
    assert signed_in_user is not None

    for path, _ in read_paths(dataset_loader.dataset):
        auth.user = signed_in_user
        signed_in = await client.get(path)
        auth.user = None
        anonymous = await client.get(path)

        assert signed_in.status_code == anonymous.status_code == 200, path
        assert signed_in.json() == anonymous.json(), path


async def test_no_api_response_is_publicly_cacheable(
    client: AsyncClient,
    app: FastAPI,
) -> None:
    # Every API response can carry a refreshed session cookie, and RFC 6265
    # section 3 lets a cache store such a response. Cloudflare edge-caches any
    # "public" response with a max-age, so a public directive on a route that
    # later gains a caller-specific field would serve one user's data to another.
    paths = [
        path
        for path, operations in app.openapi()["paths"].items()
        if "get" in operations and "{" not in path
    ]
    assert paths, "expected the OpenAPI schema to expose GET routes"

    for path in paths:
        response = await client.get(path)
        cache_control = response.headers.get("Cache-Control", "")
        assert "public" not in cache_control, path
        if response.status_code == 200:
            assert cache_control, f"{path} served 200 without a cache policy"
