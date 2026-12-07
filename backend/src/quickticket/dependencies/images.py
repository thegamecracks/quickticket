"""Image upload processing and storage service."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from hashlib import sha256
from io import BytesIO
from typing import TYPE_CHECKING, Annotated, Any, BinaryIO, Protocol
from uuid import UUID, uuid7

import anyio.to_thread
import obstore
from fastapi import Depends, UploadFile
from obstore.store import AzureStore, GCSStore, S3Store
from PIL import Image, ImageOps
from PIL.Image import Resampling
from sqlalchemy import Insert, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from quickticket.dependencies.db import AsyncSessionMakerDep
from quickticket.dependencies.state import SettingsDep
from quickticket.dependencies.store import ObjectStoreDep
from quickticket.errors import (
    FileSizeExceeded,
    FileSizeTooSmall,
    ImageAnimationNotAccepted,
    ImageDimensionsExceeded,
    ImageDimensionsTooSmall,
    ImageFormatNotAccepted,
)
from quickticket.models import (
    MimeType,
    StorageObject,
    StorageObjectID,
    StorageProvider,
    User,
)

if TYPE_CHECKING:
    from obstore import GetResult

__all__ = (
    "ImageService",
    "ImageServiceDep",
    "get_image_service",
)

Image.MAX_IMAGE_PIXELS = (2**30 // 4 // 3) // 2  # half of default

# Careful on accepted formats, some are more prone to vulnerabilities
MIME_TYPES_TO_EXTENSIONS = {
    MimeType("image/avif"): "avif",
    MimeType("image/bmp"): "bmp",
    MimeType("image/gif"): "gif",
    MimeType("image/jpeg"): "jpeg",
    MimeType("image/png"): "png",
    MimeType("image/webp"): "webp",
}
ACCEPTED_IMAGE_MIME_TYPES = tuple(MIME_TYPES_TO_EXTENSIONS)
ACCEPTED_IMAGE_FORMATS = tuple(MIME_TYPES_TO_EXTENSIONS.values())
MIN_DIMENSIONS = (128, 128)
MAX_DIMENSIONS = (6684, 6684)
MIN_FILESIZE = 1000
MAX_FILESIZE = 2**20 * 10

PRESIGNED_URL_EXPIRY = timedelta(minutes=10)
"""How long a signed image URL stays usable.

Cache freshness for these URLs must stay under this, or a client would follow
an expired redirect. See ``http_cache.IMAGE_TTL``.
"""

IMAGE_OBJECT_CACHE_CONTROL = "public, max-age=31536000, immutable"
"""Cache policy stored alongside each image object.

Object keys are content-addressed, so the bytes behind a key never change and
clients may keep them forever. This is the one ``public`` policy in the API:
images are served by the object store, not by a route that hands out cookies.
"""

log = logging.getLogger(__name__)


def _process_image(file: BinaryIO, *, size: tuple[int, int]) -> tuple[bytes, MimeType]:
    mime_type = MimeType("image/jpeg")
    fmt = MIME_TYPES_TO_EXTENSIONS[mime_type]

    with Image.open(file, formats=ACCEPTED_IMAGE_FORMATS) as image, BytesIO() as f:
        _check_not_animated(image)
        ImageDimensionsTooSmall.raise_if_below(image.size, min_size=MIN_DIMENSIONS)
        ImageDimensionsExceeded.raise_if_above(image.size, max_size=MAX_DIMENSIONS)

        # https://pillow.readthedocs.io/en/stable/reference/ImageOps.html#resize-relative-to-a-given-size
        resized = ImageOps.contain(image, size, Resampling.BICUBIC)

        # https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html#jpeg-saving
        resized.save(f, fmt, quality=75, optimize=True, progressive=True)

        return f.getvalue(), mime_type


def _check_not_animated(image: Image.Image) -> None:
    if getattr(image, "is_animated", False):
        raise ImageAnimationNotAccepted


def _build_storage_object_upsert(
    dialect_name: str,
    values: Mapping[str, Any],
) -> Insert:
    """Build the dialect-specific ``INSERT ... ON CONFLICT DO NOTHING`` statement.

    SQLite and PostgreSQL use different insert constructs, but both rely on the
    ``(storage_provider_id, object_key)`` unique constraint so that concurrent
    uploads of identical bytes converge on one row.
    """
    if dialect_name == "sqlite":
        insert = sqlite_insert(StorageObject)
    elif dialect_name == "postgresql":
        insert = postgresql_insert(StorageObject)
    else:
        raise NotImplementedError(f"Upsert not supported with dialect: {dialect_name}")

    return insert.values(**values).on_conflict_do_nothing(
        index_elements=["storage_provider_id", "object_key"],
    )


class Entity(Protocol):
    @property
    def id(self) -> UUID | None: ...


@dataclass(kw_only=True, repr=False)
class ImageService:
    """Process and store entity banners and thumbnails.

    Uploads are normalized to JPEG and keyed by entity ID plus a hash of the
    processed bytes. The storage object row is committed in its own session so
    a later request failure does not remove the record of an object that was
    already written to the object store.
    """

    make_session: AsyncSessionMakerDep
    settings: SettingsDep
    store: ObjectStoreDep

    async def get(self, obj: StorageObject) -> GetResult:
        return await self.store.get_async(obj.object_key)

    async def get_url(self, obj: StorageObject) -> str:
        assert isinstance(self.store, (AzureStore, GCSStore, S3Store))
        return await obstore.sign_async(
            self.store,
            "GET",
            obj.object_key,
            expires_in=PRESIGNED_URL_EXPIRY,
        )

    async def upload_banner(
        self,
        entity: Entity,
        file: UploadFile,
        *,
        user: User,
    ) -> StorageObject:
        base_key = f"banners/{entity.id}"
        size = (2048, 1024)
        return await self._upload(user=user, file=file, base_key=base_key, size=size)

    async def upload_thumbnail(
        self,
        entity: Entity,
        file: UploadFile,
        *,
        user: User,
    ) -> StorageObject:
        base_key = f"thumbnails/{entity.id}"
        size = (512, 512)
        return await self._upload(user=user, file=file, base_key=base_key, size=size)

    async def delete(self, object_id: StorageObjectID) -> None:
        """Best-effort delete of a storage object's blob and row.

        A failed blob deletion leaves the row in place and is not retried.
        """
        async with self.make_session.begin() as session:
            obj = await session.get(StorageObject, object_id)
            if obj is None:
                return

            try:
                await self.store.delete_async(obj.object_key)
            except FileNotFoundError:
                pass
            except Exception:
                log.exception("Failed to delete storage object blob: %s", obj.object_key)
                return

            await session.delete(obj)

    async def _upload(
        self,
        *,
        user: User,
        file: UploadFile,
        base_key: str,
        size: tuple[int, int],
    ) -> StorageObject:
        await self._check_file(file)

        image_bytes, mime_type = await anyio.to_thread.run_sync(
            partial(_process_image, file.file, size=size),
        )

        filename = self._calculate_filename(image_bytes, mime_type)
        key = f"{base_key}/{filename}"

        _ = await self.store.put_async(
            key,
            image_bytes,
            attributes={"Cache-Control": IMAGE_OBJECT_CACHE_CONTROL},
        )

        # Intentionally use a separate session to commit early
        # and avoid rolling back if an exception is raised downstream.
        async with self.make_session.begin() as session:
            provider = await self._get_storage_provider(session)
            query = _build_storage_object_upsert(
                session.get_bind().dialect.name,
                {
                    "id": StorageObjectID(uuid7()),
                    "object_key": key,
                    "filename": filename,  # TODO: is this redundant? maybe turn into property
                    "filesize": len(image_bytes),
                    "mime_type": mime_type,
                    "storage_provider_id": provider.id,
                    "user_id": user.id,
                },
            )
            await session.execute(query)

            obj = await session.scalar(
                select(StorageObject)
                .where(
                    StorageObject.storage_provider_id == provider.id,
                    StorageObject.object_key == key,
                )
                .options(selectinload(StorageObject.provider)),
            )
            if obj is None:  # pragma: no cover
                raise RuntimeError(
                    f"StorageObject missing after upsert: provider={provider.id!r}, key={key!r}",
                )

        return obj

    async def _check_file(self, file: UploadFile) -> None:
        if file.content_type not in ACCEPTED_IMAGE_MIME_TYPES:
            raise ImageFormatNotAccepted(file.content_type, ACCEPTED_IMAGE_MIME_TYPES)
        FileSizeTooSmall.raise_if_below(file.size, min_filesize=MIN_FILESIZE)
        FileSizeExceeded.raise_if_above(file.size, max_filesize=MAX_FILESIZE)

    @staticmethod
    def _calculate_filename(data: bytes, mime_type: MimeType) -> str:
        ext = MIME_TYPES_TO_EXTENSIONS[mime_type]
        data_hash = sha256(data).hexdigest()[:32]
        return f"{data_hash}.{ext}"

    async def _get_storage_provider(self, session: AsyncSession) -> StorageProvider:
        assert self.settings.s3 is not None
        url = str(self.settings.s3.url.get_secret_value())
        region = self.settings.s3.region.get_secret_value()

        # Should this be cached?
        provider = await session.scalar(
            select(StorageProvider).where(
                StorageProvider.endpoint == url,
                StorageProvider.region == region,
            ),
        )

        if provider is None:
            provider = StorageProvider(
                endpoint=url,
                region=region,
                bucket="",  # TODO: is this really needed? bucket goes in url
                cdn_base_url="",  # TODO: add CDN url
            )
            session.add(provider)

        return provider


async def get_image_service(
    make_session: AsyncSessionMakerDep,
    settings: SettingsDep,
    store: ObjectStoreDep,
) -> ImageService:
    return ImageService(make_session=make_session, settings=settings, store=store)


ImageServiceDep = Annotated[ImageService, Depends(get_image_service)]
