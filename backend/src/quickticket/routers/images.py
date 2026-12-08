"""Route factories for uploading entity banners and thumbnails."""

import logging
from collections.abc import Callable, Sequence
from typing import Protocol
from uuid import UUID

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import AwareDatetime, BaseModel
from sqlalchemy.orm import joinedload
from sqlalchemy.orm.interfaces import ORMOption

from quickticket.dependencies.auth import RequiredUserDep
from quickticket.dependencies.db import AsyncSessionDep
from quickticket.dependencies.http_cache import IMAGE_TTL, CacheControlDep
from quickticket.dependencies.images import ImageServiceDep
from quickticket.dependencies.models import get_organization_controller
from quickticket.dependencies.store import ObjectStoreDep
from quickticket.errors import ORMEntityNotFound
from quickticket.models import (
    Base,
    MimeType,
    OrganizationID,
    OrganizationMemberPermissions,
    StorageObject,
    StorageObjectID,
)

log = logging.getLogger(__name__)


class ImageRead(BaseModel):
    id: UUID
    filename: str
    filesize: int
    mime_type: MimeType
    created_at: AwareDatetime


class BannerEntity(Protocol):
    banner: StorageObject | None
    banner_id: StorageObjectID | None

    @property
    def id(self) -> UUID | None: ...


class ThumbnailEntity(Protocol):
    thumbnail: StorageObject | None
    thumbnail_id: StorageObjectID | None

    @property
    def id(self) -> UUID | None: ...


def create_banner_routes[T: BannerEntity](
    entity_cls: type[T],
    *,
    get_organization_id: Callable[[T], OrganizationID],
    options: Sequence[ORMOption],
) -> APIRouter:
    """Create a router for modifying an entity's banner.

    :param entity_cls:
        The entity class to add routes for.
        Must inherit from :class:`Base`.
    :param get_organization_id:
        The function for retrieving the entity's associated organization.
    :param options:
        A list of ORM options passed to `session.get()`.
        Useful when the entity's parent organization needs to be retrieved
        from a relationship.
    """
    assert issubclass(entity_cls, Base)  # intersection type in ty

    router = APIRouter()
    # A banner is one row reached through a many-to-one, so joinedload() reads
    # it in the same query; selectinload() would add a statement per request.
    load_banner = joinedload(entity_cls.banner)  # ty: ignore[invalid-argument-type]
    entity_name = entity_cls.__tablename__

    @router.get(
        "/{entity_id}/banner",
        name=f"get_{entity_name}_banner",
        response_model=None,
        responses={
            307: {"description": "Redirecting to image source."},
            404: {"description": "The image does not exist."},
        },
        status_code=404,
    )
    async def get_banner(
        session: AsyncSessionDep,
        images: ImageServiceDep,
        cache: CacheControlDep,
        entity_id: UUID,
    ) -> RedirectResponse | None:
        """Get this entity's banner."""
        # Both 404 branches below are heuristically cacheable, so deny storage
        # until there is an image whose redirect is worth reusing.
        cache.no_store()
        entity = await session.get(entity_cls, entity_id, options=[*options, load_banner])
        if entity is None:
            raise ORMEntityNotFound(entity_cls, entity_id)
        if entity.banner is None:
            return None
        cache.cache_for(IMAGE_TTL)
        return RedirectResponse(await images.get_url(entity.banner), 307)

    @router.put(
        "/{entity_id}/banner",
        name=f"set_{entity_name}_banner",
        response_model=ImageRead,
    )
    async def set_banner(
        user: RequiredUserDep,
        session: AsyncSessionDep,
        images: ImageServiceDep,
        entity_id: UUID,
        file: UploadFile,
    ) -> StorageObject:
        """Set this entity's banner."""
        entity = await session.get(entity_cls, entity_id, options=options)
        if entity is None:
            raise ORMEntityNotFound(entity_cls, entity_id)

        controller = await get_organization_controller(session, user, get_organization_id(entity))
        controller.assert_permissions(OrganizationMemberPermissions.OWNER)

        banner = await images.upload_banner(entity, file, user=user)
        entity.banner, old_id = banner, entity.banner_id

        # Commit before cleanup so the entity cannot point at a deleted blob.
        await session.commit()  # DANGER: subsequent queries on session will break!

        if old_id is not None and old_id != entity.banner.id:
            await images.delete(old_id)

        return entity.banner

    @router.delete(
        "/{entity_id}/banner",
        name=f"delete_{entity_name}_banner",
        status_code=204,
    )
    async def delete_banner(
        user: RequiredUserDep,
        session: AsyncSessionDep,
        store: ObjectStoreDep,
        entity_id: UUID,
    ) -> None:
        """Delete this entity's banner."""
        entity = await session.get(entity_cls, entity_id, options=[*options, load_banner])
        if entity is None:
            raise ORMEntityNotFound(entity_cls, entity_id)

        controller = await get_organization_controller(session, user, get_organization_id(entity))
        controller.assert_permissions(OrganizationMemberPermissions.OWNER)

        banner = entity.banner
        if banner is None:
            raise HTTPException(404, "Image not set")

        await store.delete_async(banner.object_key)
        await session.delete(banner)

    return router


def create_thumbnail_routes[T: ThumbnailEntity](
    entity_cls: type[T],
    *,
    get_organization_id: Callable[[T], OrganizationID],
    options: Sequence[ORMOption],
) -> APIRouter:
    """Create a router for modifying an entity's thumbnail.

    :param entity_cls:
        The entity class to add routes for.
        Must inherit from :class:`Base`.
    :param get_organization_id:
        The function for retrieving the entity's associated organization.
    :param options:
        A list of ORM options passed to `session.get()`.
        Useful when the entity's parent organization needs to be retrieved
        from a relationship.
    """
    assert issubclass(entity_cls, Base)  # intersection type in ty

    router = APIRouter()
    # Same as the banner above: one many-to-one row, so join instead of selectin.
    load_thumbnail = joinedload(entity_cls.thumbnail)  # ty: ignore[invalid-argument-type]
    entity_name = entity_cls.__tablename__

    @router.get(
        "/{entity_id}/thumbnail",
        name=f"get_{entity_name}_thumbnail",
        response_model=None,
        responses={
            307: {"description": "Redirecting to image source."},
            404: {"description": "The image does not exist."},
        },
        status_code=404,
    )
    async def get_thumbnail(
        session: AsyncSessionDep,
        images: ImageServiceDep,
        cache: CacheControlDep,
        entity_id: UUID,
    ) -> RedirectResponse | None:
        """Get this entity's thumbnail."""
        # Both 404 branches below are heuristically cacheable, so deny storage
        # until there is an image whose redirect is worth reusing.
        cache.no_store()
        entity = await session.get(entity_cls, entity_id, options=[*options, load_thumbnail])
        if entity is None:
            raise ORMEntityNotFound(entity_cls, entity_id)
        if entity.thumbnail is None:
            return None
        cache.cache_for(IMAGE_TTL)
        return RedirectResponse(await images.get_url(entity.thumbnail), 307)

    @router.put(
        "/{entity_id}/thumbnail",
        name=f"set_{entity_name}_thumbnail",
        response_model=ImageRead,
    )
    async def set_thumbnail(
        user: RequiredUserDep,
        session: AsyncSessionDep,
        images: ImageServiceDep,
        entity_id: UUID,
        file: UploadFile,
    ) -> StorageObject:
        """Set this entity's thumbnail."""
        entity = await session.get(entity_cls, entity_id, options=options)
        if entity is None:
            raise ORMEntityNotFound(entity_cls, entity_id)

        controller = await get_organization_controller(session, user, get_organization_id(entity))
        controller.assert_permissions(OrganizationMemberPermissions.OWNER)

        thumbnail = await images.upload_thumbnail(entity, file, user=user)
        entity.thumbnail, old_id = thumbnail, entity.thumbnail_id

        # Commit before cleanup so the entity cannot point at a deleted blob.
        await session.commit()  # DANGER: subsequent queries on session will break!

        if old_id is not None and old_id != entity.thumbnail.id:
            await images.delete(old_id)

        return entity.thumbnail

    @router.delete(
        "/{entity_id}/thumbnail",
        name=f"delete_{entity_name}_thumbnail",
        status_code=204,
    )
    async def delete_thumbnail(
        user: RequiredUserDep,
        session: AsyncSessionDep,
        store: ObjectStoreDep,
        entity_id: UUID,
    ) -> None:
        """Delete this entity's thumbnail."""
        entity = await session.get(entity_cls, entity_id, options=[*options, load_thumbnail])
        if entity is None:
            raise ORMEntityNotFound(entity_cls, entity_id)

        controller = await get_organization_controller(session, user, get_organization_id(entity))
        controller.assert_permissions(OrganizationMemberPermissions.OWNER)

        thumbnail = entity.thumbnail
        if thumbnail is None:
            raise HTTPException(404, "Image not set")

        await store.delete_async(thumbnail.object_key)
        await session.delete(thumbnail)

    return router
