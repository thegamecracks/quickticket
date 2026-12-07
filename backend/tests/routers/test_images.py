"""Tests for banner and thumbnail image routes."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from io import BytesIO
from os import urandom
from typing import Any, Protocol
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
import time_machine
from fastapi import FastAPI, Request, UploadFile
from fastapi.datastructures import Headers
from httpx2 import AsyncClient, Response
from limits import RateLimitItem, parse
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload
from starlette.routing import get_route_path

from quickticket.dependencies.images import ImageService
from quickticket.dependencies.ratelimits import get_ratelimit_rules, get_request_limits
from quickticket.dependencies.store import Store
from quickticket.models import (
    Event,
    Organization,
    OrganizationMember,
    OrganizationMemberPermissions,
    StorageObject,
    StorageObjectID,
    User,
    Venue,
)
from tests.fixtures.auth import AuthController
from tests.fixtures.time import MakeTraveller

ENTITY_CLASSES = pytest.mark.parametrize("entity_cls", [Venue, Event], ids=["venue", "event"])
IMAGE_KINDS = pytest.mark.parametrize("kind", ["banner", "thumbnail"])
NOT_FOUND_ID = UUID("00000000-0000-0000-0000-000000000000")

# ImageOps.contain() results for the 640x640 black image fixture, which is
# upscaled to fill the configured maximum box for each image kind.
EXPECTED_SIZES = {
    "banner": (1024, 1024),
    "thumbnail": (512, 512),
}


@dataclass(kw_only=True)
class SeededEntity:
    entity: Venue | Event
    organization: Organization


def make_upload_file(
    data: bytes,
    *,
    filename: str = "image.webp",
    content_type: str = "image/webp",
) -> UploadFile:
    return UploadFile(
        BytesIO(data),
        filename=filename,
        size=len(data),
        headers=Headers({"Content-Type": content_type}),
    )


def make_image(size: tuple[int, int], *, noise: bool = False) -> UploadFile:
    """Build a webp upload with the given dimensions.

    Noise is incompressible, so use it when the image must clear MIN_FILESIZE.
    """
    if noise:
        image = Image.frombytes("L", size, urandom(size[0] * size[1]))
    else:
        image = Image.new("L", size)

    with BytesIO() as f:
        image.save(f, "webp", quality=0, method=0)
        return make_upload_file(f.getvalue(), filename="image.webp")


IMAGE_COLLECTIONS: dict[type[Venue | Event], str] = {Venue: "venues", Event: "events"}
"""The route collection serving each entity's images."""


def entity_image_url(entity: Venue | Event, kind: str) -> str:
    return f"/api/{IMAGE_COLLECTIONS[type(entity)]}/{entity.id}/{kind}"


async def put_image(
    client: AsyncClient,
    entity: Venue | Event,
    kind: str,
    image: UploadFile,
) -> Response:
    file = (image.filename, image.file, image.content_type)
    return await client.put(entity_image_url(entity, kind), files={"file": file})


async def seed_entity(
    make_session: async_sessionmaker[AsyncSession],
    entity_cls: type[Venue | Event],
    user: User,
    *,
    permissions: OrganizationMemberPermissions | None = (OrganizationMemberPermissions.OWNER),
) -> SeededEntity:
    """Create an organization and one entity owned by it.

    :param permissions:
        The authenticated user's permissions in the organization.
        Pass ``None`` to leave the user out of the organization entirely.
    """
    organization = Organization(display_name="Test Organization")
    venue = Venue(
        organization_id=organization.id,
        display_name="Test Venue",
        description="A venue for testing.",
        category="Sports",
        location_name="Test Stadium",
    )
    models: list[Any] = [organization, venue]

    if permissions is not None:
        models.append(
            OrganizationMember(
                organization_id=organization.id,
                user_id=user.id,
                permissions=permissions,
            ),
        )

    entity: Venue | Event
    if entity_cls is Venue:
        entity = venue
    else:
        entity = Event(
            venue_id=venue.id,
            display_name="Test Event",
            description="An event for testing.",
            category="Sports",
            starts_at=datetime.now(UTC) + timedelta(days=1),
            ends_at=datetime.now(UTC) + timedelta(days=2),
        )
        models.append(entity)

    async with make_session.begin() as session:
        session.add_all(models)

    return SeededEntity(entity=entity, organization=organization)


async def get_stored_image(
    make_session: async_sessionmaker[AsyncSession],
    entity_cls: type[Venue | Event],
    entity_id: UUID,
    kind: str,
) -> StorageObject | None:
    async with make_session.begin() as session:
        stored = await session.get(
            entity_cls,
            entity_id,
            options=[selectinload(getattr(entity_cls, kind))],
        )
        assert stored is not None
        return getattr(stored, kind)


@pytest.fixture
def user(auth: AuthController) -> User:
    assert auth.user is not None
    return auth.user


@pytest.fixture
def alt_image() -> UploadFile:
    """Return an image whose bytes differ from the shared image fixture."""
    with BytesIO() as f:
        Image.new("L", (640, 640), color=255).save(f, "webp", quality=0, method=0)
        return make_upload_file(f.getvalue(), filename="alt.webp")


@pytest.fixture
def too_small_image() -> UploadFile:
    """Width is within bounds, but the height is below MIN_DIMENSIONS."""
    return make_image((400, 64), noise=True)


@pytest.fixture
def tiny_image() -> UploadFile:
    """Return a valid image below MIN_FILESIZE, rejected before processing."""
    return make_image((128, 128))


@pytest.fixture
def too_large_image() -> UploadFile:
    """Width is within bounds, but the height exceeds MAX_DIMENSIONS."""
    return make_image((128, 6685))


class OverrideImageLimits(Protocol):
    def __call__(self, method: str, limit: str, /) -> object: ...


@pytest.fixture
def override_image_limits(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> OverrideImageLimits:
    """Replace image mutation limits with a tiny limit for a test."""

    def install(method: str, limit: str) -> None:
        async def override(request: Request) -> Sequence[RateLimitItem]:
            path = get_route_path(request.scope)
            if request.method == method and path.endswith(("/banner", "/thumbnail")):
                return [parse(limit)]
            rules = await get_ratelimit_rules()
            return await get_request_limits(request, rules)

        monkeypatch.setitem(app.dependency_overrides, get_request_limits, override)

    return install


@pytest.fixture
def animated_image() -> UploadFile:
    frames = [Image.new("L", (640, 640), color=color) for color in (0, 255)]
    with BytesIO() as f:
        frames[0].save(
            f,
            "webp",
            save_all=True,
            append_images=frames[1:],
            duration=100,
            loop=0,
        )
        return make_upload_file(f.getvalue(), filename="animated.webp")


@pytest.fixture
def oversized_animated_image() -> UploadFile:
    """Animated and too large, so the animation check must win over the size check."""
    frames = [Image.new("L", (6685, 128), color=color) for color in (0, 255)]
    with BytesIO() as f:
        frames[0].save(
            f,
            "webp",
            save_all=True,
            append_images=frames[1:],
            duration=100,
            loop=0,
        )
        return make_upload_file(f.getvalue(), filename="animated.webp")


@pytest.fixture
def get_url_mock(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Fake signed URLs; the real implementation requires a cloud object store."""
    mock = AsyncMock(return_value="https://example.com/image.jpeg")
    monkeypatch.setattr(ImageService, "get_url", mock)
    return mock


@ENTITY_CLASSES
@IMAGE_KINDS
async def test_set_image(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    entity_cls: type[Venue | Event],
    kind: str,
    image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, entity_cls, user)

    response = await put_image(client, seeded.entity, kind, image)
    assert response.status_code == 200
    data = response.json()

    assert set(data) == {"id", "filename", "filesize", "mime_type", "created_at"}
    assert data["id"] is not None
    assert data["filename"].endswith(".jpeg")
    assert data["mime_type"] == "image/jpeg"
    assert data["created_at"] is not None

    object_key = f"{kind}s/{seeded.entity.id}/{data['filename']}"
    stored_object = await store.get_async(object_key)
    stored_bytes = bytes(stored_object.bytes())
    with Image.open(BytesIO(stored_bytes)) as processed:
        assert processed.format == "JPEG"
        assert processed.size == EXPECTED_SIZES[kind]

    # Keys are content-addressed, so the bytes behind a key never change.
    assert stored_object.attributes["Cache-Control"] == ("public, max-age=31536000, immutable")

    stored = await get_stored_image(make_session, entity_cls, seeded.entity.id, kind)
    assert stored is not None
    assert stored.id == StorageObjectID(UUID(data["id"]))
    assert stored.user_id == user.id
    assert stored.filesize == len(stored_bytes)
    assert data["filesize"] == len(stored_bytes)

    head = await store.head_async(object_key)
    assert head["size"] == len(stored_bytes)


async def test_set_image_filename_is_content_addressed(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    black_image_bytes: bytes,
    alt_image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)

    uploads = [
        await put_image(client, seeded.entity, "banner", make_upload_file(black_image_bytes))
        for _ in range(2)
    ]
    assert [response.status_code for response in uploads] == [200, 200]
    assert uploads[0].json()["filename"] == uploads[1].json()["filename"]

    alt = await put_image(client, seeded.entity, "banner", alt_image)
    assert alt.status_code == 200
    assert alt.json()["filename"] != uploads[0].json()["filename"]


@ENTITY_CLASSES
@IMAGE_KINDS
async def test_get_image(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    entity_cls: type[Venue | Event],
    kind: str,
    image: UploadFile,
    get_url_mock: AsyncMock,
) -> None:
    seeded = await seed_entity(make_session, entity_cls, user)

    put_response = await put_image(client, seeded.entity, kind, image)
    assert put_response.status_code == 200

    response = await client.get(entity_image_url(seeded.entity, kind))
    assert response.status_code == 307
    assert response.headers["location"] == "https://example.com/image.jpeg"
    assert response.headers.get_list("cache-control") == ["private, max-age=300"]

    assert get_url_mock.await_args is not None
    (stored,) = get_url_mock.await_args.args
    assert stored.id == StorageObjectID(UUID(put_response.json()["id"]))


@ENTITY_CLASSES
@IMAGE_KINDS
async def test_get_image_not_set(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    entity_cls: type[Venue | Event],
    kind: str,
) -> None:
    seeded = await seed_entity(make_session, entity_cls, user)

    response = await client.get(entity_image_url(seeded.entity, kind))
    assert response.status_code == 404
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() is None


@IMAGE_KINDS
async def test_replace_image(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    kind: str,
    image: UploadFile,
    alt_image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)

    first = await put_image(client, seeded.entity, kind, image)
    assert first.status_code == 200
    first_id = StorageObjectID(UUID(first.json()["id"]))
    first_stored = await get_stored_image(make_session, Venue, seeded.entity.id, kind)
    assert first_stored is not None
    first_key = first_stored.object_key

    second = await put_image(client, seeded.entity, kind, alt_image)
    assert second.status_code == 200
    first_data, second_data = first.json(), second.json()
    assert first_data["id"] != second_data["id"]
    assert first_data["filename"] != second_data["filename"]

    stored = await get_stored_image(make_session, Venue, seeded.entity.id, kind)
    assert stored is not None
    assert stored.id == StorageObjectID(UUID(second_data["id"]))

    async with make_session.begin() as session:
        assert await session.get(StorageObject, first_id) is None
    with pytest.raises(FileNotFoundError):
        await store.head_async(first_key)


async def test_replace_image_identical_bytes(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    black_image_bytes: bytes,
) -> None:
    """Uploading identical bytes reuses the existing StorageObject."""
    seeded = await seed_entity(make_session, Venue, user)

    first = await put_image(client, seeded.entity, "banner", make_upload_file(black_image_bytes))
    second = await put_image(client, seeded.entity, "banner", make_upload_file(black_image_bytes))
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()

    async with make_session.begin() as session:
        objects = list(await session.scalars(select(StorageObject).order_by(StorageObject.id)))

    assert len(objects) == 1
    assert objects[0].id == StorageObjectID(UUID(second.json()["id"]))


@IMAGE_KINDS
async def test_replace_image_keeps_old_row_on_cleanup_failure(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    kind: str,
    image: UploadFile,
    alt_image: UploadFile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)
    first = await put_image(client, seeded.entity, kind, image)
    assert first.status_code == 200
    old = await get_stored_image(make_session, Venue, seeded.entity.id, kind)
    assert old is not None

    monkeypatch.setattr(store, "delete_async", AsyncMock(side_effect=PermissionError))
    second = await put_image(client, seeded.entity, kind, alt_image)
    assert second.status_code == 200

    async with make_session.begin() as session:
        old_row = await session.get(StorageObject, old.id)
        entity = await session.get(Venue, seeded.entity.id)
    assert old_row is not None
    assert entity is not None
    assert getattr(entity, f"{kind}_id") == StorageObjectID(UUID(second.json()["id"]))

    head = await store.head_async(old.object_key)
    assert head["size"] == old.filesize


@ENTITY_CLASSES
@IMAGE_KINDS
async def test_get_image_entity_not_found(
    client: AsyncClient,
    entity_cls: type[Venue | Event],
    kind: str,
) -> None:
    response = await client.get(f"/api/{entity_cls.__tablename__}s/{NOT_FOUND_ID}/{kind}")
    assert response.status_code == 404
    assert response.json() == {
        "detail": f"{entity_cls.__name__} not found: {NOT_FOUND_ID}",
    }


@ENTITY_CLASSES
@IMAGE_KINDS
async def test_get_image_entity_not_found_uppercase_id(
    client: AsyncClient,
    entity_cls: type[Venue | Event],
    kind: str,
) -> None:
    response = await client.get(
        f"/api/{entity_cls.__tablename__}s/{str(NOT_FOUND_ID).upper()}/{kind}",
    )
    assert response.status_code == 404
    assert response.json() == {
        "detail": f"{entity_cls.__name__} not found: {NOT_FOUND_ID}",
    }


@ENTITY_CLASSES
@IMAGE_KINDS
async def test_delete_image(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    entity_cls: type[Venue | Event],
    kind: str,
    image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, entity_cls, user)
    put_response = await put_image(client, seeded.entity, kind, image)
    assert put_response.status_code == 200

    stored = await get_stored_image(make_session, entity_cls, seeded.entity.id, kind)
    assert stored is not None
    object_id = stored.id
    object_key = stored.object_key

    response = await client.delete(entity_image_url(seeded.entity, kind))
    assert response.status_code == 204
    assert response.content == b""

    with pytest.raises(FileNotFoundError):
        await store.head_async(object_key)

    async with make_session.begin() as session:
        deleted = await session.get(StorageObject, object_id)
        entity = await session.get(entity_cls, seeded.entity.id)
    assert deleted is None
    assert entity is not None
    assert getattr(entity, f"{kind}_id") is None

    stored = await get_stored_image(make_session, entity_cls, seeded.entity.id, kind)
    assert stored is None

    response = await client.get(entity_image_url(seeded.entity, kind))
    assert response.status_code == 404
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() is None

    response = await client.delete(entity_image_url(seeded.entity, kind))
    assert response.status_code == 404
    assert response.json() == {"detail": "Image not set"}


async def test_delete_image_preserves_other_image(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    image: UploadFile,
    alt_image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)

    banner_response = await put_image(client, seeded.entity, "banner", image)
    thumbnail_response = await put_image(client, seeded.entity, "thumbnail", alt_image)
    assert banner_response.status_code == 200
    assert thumbnail_response.status_code == 200

    banner = await get_stored_image(make_session, Venue, seeded.entity.id, "banner")
    thumbnail = await get_stored_image(make_session, Venue, seeded.entity.id, "thumbnail")
    assert banner is not None
    assert thumbnail is not None
    thumbnail_id = thumbnail.id
    thumbnail_key = thumbnail.object_key

    response = await client.delete(entity_image_url(seeded.entity, "banner"))
    assert response.status_code == 204

    with pytest.raises(FileNotFoundError):
        await store.head_async(banner.object_key)

    async with make_session.begin() as session:
        deleted = await session.get(StorageObject, banner.id)
        remaining = await session.get(StorageObject, thumbnail_id)
        entity = await session.get(Venue, seeded.entity.id)
    assert deleted is None
    assert remaining is not None
    assert entity is not None
    assert entity.banner_id is None
    assert entity.thumbnail_id == thumbnail_id

    head = await store.head_async(thumbnail_key)
    assert head["size"] == thumbnail.filesize
    stored = await get_stored_image(make_session, Venue, seeded.entity.id, "thumbnail")
    assert stored is not None
    assert stored.id == thumbnail_id


async def test_delete_image_store_failure(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    image: UploadFile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)
    put_response = await put_image(client, seeded.entity, "banner", image)
    assert put_response.status_code == 200

    stored = await get_stored_image(make_session, Venue, seeded.entity.id, "banner")
    assert stored is not None
    object_id = stored.id
    object_key = stored.object_key

    monkeypatch.setattr(store, "delete_async", AsyncMock(side_effect=FileNotFoundError))

    with pytest.raises(FileNotFoundError):
        await client.delete(entity_image_url(seeded.entity, "banner"))

    async with make_session.begin() as session:
        row = await session.get(StorageObject, object_id)
        entity = await session.get(Venue, seeded.entity.id)
    assert row is not None
    assert row.id == object_id
    assert entity is not None
    assert entity.banner_id == object_id

    head = await store.head_async(object_key)
    assert head["size"] == stored.filesize


@IMAGE_KINDS
async def test_delete_image_not_set(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    kind: str,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)

    response = await client.delete(entity_image_url(seeded.entity, kind))
    assert response.status_code == 404
    assert response.json() == {"detail": "Image not set"}


@ENTITY_CLASSES
@IMAGE_KINDS
async def test_delete_image_entity_not_found(
    client: AsyncClient,
    entity_cls: type[Venue | Event],
    kind: str,
) -> None:
    response = await client.delete(f"/api/{entity_cls.__tablename__}s/{NOT_FOUND_ID}/{kind}")
    assert response.status_code == 404
    assert response.json() == {
        "detail": f"{entity_cls.__name__} not found: {NOT_FOUND_ID}",
    }


@pytest.mark.parametrize(
    ("entity_cls", "kind"),
    [(Venue, "banner"), (Event, "thumbnail")],
    ids=["venue-banner", "event-thumbnail"],
)
async def test_set_image_unauthenticated(
    client: AsyncClient,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    entity_cls: type[Venue | Event],
    kind: str,
    image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, entity_cls, user)
    auth.user = None

    response = await put_image(client, seeded.entity, kind, image)
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


@ENTITY_CLASSES
async def test_set_image_non_member(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    entity_cls: type[Venue | Event],
    image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, entity_cls, user, permissions=None)

    response = await put_image(client, seeded.entity, "banner", image)
    assert response.status_code == 403
    assert response.json() == {
        "detail": f"User ({user.id}) is not a member of organization ({seeded.organization.id})",
    }


@ENTITY_CLASSES
async def test_set_image_insufficient_permissions(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    entity_cls: type[Venue | Event],
    image: UploadFile,
) -> None:
    seeded = await seed_entity(
        make_session,
        entity_cls,
        user,
        permissions=OrganizationMemberPermissions(0),
    )

    response = await put_image(client, seeded.entity, "banner", image)
    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            f"Organization member ({seeded.organization.id}, {user.id}) missing permissions: OWNER"
        ),
    }


async def test_set_image_forbidden_does_not_upload(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, Venue, user, permissions=None)

    response = await put_image(client, seeded.entity, "banner", image)
    assert response.status_code == 403

    async with make_session.begin() as session:
        count = await session.scalar(select(func.count()).select_from(StorageObject))
    assert count == 0
    assert [batch async for batch in store.list_async()] == []


@pytest.mark.parametrize(
    ("entity_cls", "kind"),
    [(Venue, "banner"), (Event, "thumbnail")],
    ids=["venue-banner", "event-thumbnail"],
)
async def test_set_image_entity_not_found(
    client: AsyncClient,
    entity_cls: type[Venue | Event],
    kind: str,
    image: UploadFile,
) -> None:
    file = (image.filename, image.file, image.content_type)
    response = await client.put(
        f"/api/{entity_cls.__tablename__}s/{NOT_FOUND_ID}/{kind}",
        files={"file": file},
    )
    assert response.status_code == 404
    assert response.json() == {
        "detail": f"{entity_cls.__name__} not found: {NOT_FOUND_ID}",
    }


async def test_set_image_invalid_content_type(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)
    not_an_image = make_upload_file(
        b"not an image",
        filename="notes.txt",
        content_type="text/plain",
    )

    response = await put_image(client, seeded.entity, "banner", not_an_image)
    assert response.status_code == 415
    assert response.json() == {"detail": "Image format not accepted: text/plain"}


async def test_set_image_oversized(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    image: UploadFile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)
    monkeypatch.setattr("quickticket.dependencies.images.MAX_FILESIZE", 100)
    assert image.size is not None

    response = await put_image(client, seeded.entity, "banner", image)
    assert response.status_code == 400
    assert response.json() == {
        "detail": f"File size exceeded: {image.size:,d}B > 100B",
    }


async def test_set_image_filesize_too_small(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    tiny_image: UploadFile,
) -> None:
    # _check_file is shared by both kinds, so one kind suffices.
    seeded = await seed_entity(make_session, Venue, user)
    assert tiny_image.size is not None

    response = await put_image(client, seeded.entity, "banner", tiny_image)
    assert response.status_code == 400
    assert response.json() == {
        "detail": f"File size too small: {tiny_image.size:,d}B < 1,000B",
    }

    async with make_session.begin() as session:
        count = await session.scalar(select(func.count()).select_from(StorageObject))
    assert count == 0
    assert [batch async for batch in store.list_async()] == []


async def test_set_image_dimensions_too_small(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    too_small_image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)

    response = await put_image(client, seeded.entity, "banner", too_small_image)
    assert response.status_code == 400
    assert response.json() == {"detail": "Image dimensions too small: 400x64 < 128x128"}

    async with make_session.begin() as session:
        count = await session.scalar(select(func.count()).select_from(StorageObject))
    assert count == 0
    assert [batch async for batch in store.list_async()] == []


async def test_set_image_dimensions_too_large(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    too_large_image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)

    response = await put_image(client, seeded.entity, "banner", too_large_image)
    assert response.status_code == 400
    assert response.json() == {"detail": "Image dimensions too large: 128x6685 > 6684x6684"}

    async with make_session.begin() as session:
        count = await session.scalar(select(func.count()).select_from(StorageObject))
    assert count == 0
    assert [batch async for batch in store.list_async()] == []


async def test_set_image_unidentified(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)
    not_an_image = make_upload_file(b"not an image" * 200, filename="image.webp")

    response = await put_image(client, seeded.entity, "banner", not_an_image)
    assert response.status_code == 415
    assert response.json() == {"detail": "Image format not accepted"}


async def test_set_image_decompression_bomb(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    image: UploadFile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)
    # The shared image is larger than this, but well under the real threshold
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)

    response = await put_image(client, seeded.entity, "banner", image)
    assert response.status_code == 400
    assert response.json() == {"detail": "Image exceeds maximum pixel count"}


async def test_set_image_animated(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    animated_image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)

    response = await put_image(client, seeded.entity, "banner", animated_image)
    assert response.status_code == 415
    assert response.json() == {"detail": "Animated image not accepted"}


async def test_set_image_rejects_animation_before_dimensions(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    oversized_animated_image: UploadFile,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)

    response = await put_image(client, seeded.entity, "banner", oversized_animated_image)
    assert response.status_code == 415
    assert response.json() == {"detail": "Animated image not accepted"}


# Freezing exactly on a minute boundary makes the limiter advertise a retry
# delay of 0, so the frozen instant sits halfway through a window.
@time_machine.travel(datetime(2027, 1, 1, 0, 0, 30, tzinfo=UTC), tick=False)
async def test_set_image_ratelimited(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    image: UploadFile,
    alt_image: UploadFile,
    override_image_limits: OverrideImageLimits,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)
    override_image_limits("PUT", "1/minute")

    first = await put_image(client, seeded.entity, "banner", image)
    assert first.status_code == 200
    assert first.headers["x-ratelimit-limit"] == "1"
    assert first.headers["x-ratelimit-remaining"] == "0"

    second = await put_image(client, seeded.entity, "banner", alt_image)
    assert second.status_code == 429
    assert second.headers["x-ratelimit-limit"] == "1"
    assert second.headers["x-ratelimit-remaining"] == "0"
    assert second.headers["retry-after"] == "30"
    assert second.headers["x-ratelimit-reset-after"] == "30"
    assert second.json() == {"detail": "You are currently ratelimited for 30.0 seconds."}

    async with make_session.begin() as session:
        count = await session.scalar(select(func.count()).select_from(StorageObject))
    assert count == 1


async def test_set_image_ratelimited_retry_succeeds(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    image: UploadFile,
    alt_image: UploadFile,
    override_image_limits: OverrideImageLimits,
    make_traveller: MakeTraveller,
) -> None:
    """A client that waits out Retry-After must be let through.

    The frozen instant is fractional so the advertised delay rounds up past the
    window boundary, the way a real request's arrival time does.
    """
    seeded = await seed_entity(make_session, Venue, user)
    override_image_limits("PUT", "1/minute")
    traveller = make_traveller(datetime(2027, 1, 1, 0, 0, 30, 500000, tzinfo=UTC))

    first = await put_image(client, seeded.entity, "banner", image)
    assert first.status_code == 200

    second = await put_image(client, seeded.entity, "banner", alt_image)
    assert second.status_code == 429
    retry_after = int(second.headers["retry-after"])
    assert retry_after > 0

    traveller.shift(timedelta(seconds=retry_after))
    third = await put_image(client, seeded.entity, "banner", alt_image)
    assert third.status_code == 200

    # The retry must have stored its image, not just returned a stale success.
    stored = await get_stored_image(make_session, Venue, seeded.entity.id, "banner")
    assert stored is not None
    assert stored.id == StorageObjectID(UUID(third.json()["id"]))

    # Replacing the first image also removed its storage row.
    async with make_session.begin() as session:
        count = await session.scalar(select(func.count()).select_from(StorageObject))
    assert count == 1


async def test_failed_set_image_counts_towards_ratelimit(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    image: UploadFile,
    override_image_limits: OverrideImageLimits,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)
    override_image_limits("PUT", "1/minute")
    not_an_image = make_upload_file(
        b"not an image",
        filename="notes.txt",
        content_type="text/plain",
    )

    failed = await put_image(client, seeded.entity, "banner", not_an_image)
    assert failed.status_code == 415

    limited = await put_image(client, seeded.entity, "banner", image)
    assert limited.status_code == 429


async def test_delete_image_ratelimited(
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
    store: Store,
    user: User,
    image: UploadFile,
    override_image_limits: OverrideImageLimits,
) -> None:
    seeded = await seed_entity(make_session, Venue, user)
    put_response = await put_image(client, seeded.entity, "banner", image)
    assert put_response.status_code == 200

    stored = await get_stored_image(make_session, Venue, seeded.entity.id, "banner")
    assert stored is not None
    object_id = stored.id
    object_key = stored.object_key

    override_image_limits("DELETE", "1/minute")

    first = await client.delete(entity_image_url(seeded.entity, "banner"))
    assert first.status_code == 204
    assert first.headers["x-ratelimit-limit"] == "1"
    assert first.headers["x-ratelimit-remaining"] == "0"

    with pytest.raises(FileNotFoundError):
        await store.head_async(object_key)

    second = await client.delete(entity_image_url(seeded.entity, "banner"))
    assert second.status_code == 429
    assert second.headers["x-ratelimit-limit"] == "1"

    with pytest.raises(FileNotFoundError):
        await store.head_async(object_key)

    async with make_session.begin() as session:
        row = await session.get(StorageObject, object_id)
    assert row is None

    stored = await get_stored_image(make_session, Venue, seeded.entity.id, "banner")
    assert stored is None
