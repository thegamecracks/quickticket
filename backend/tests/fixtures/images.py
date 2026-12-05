"""Fixtures supplying valid image uploads for the image routes."""

from io import BytesIO

import pytest
from fastapi import UploadFile
from fastapi.datastructures import Headers
from PIL import Image

from quickticket.dependencies.images import MIN_FILESIZE

__all__ = (
    "black_image_bytes",
    "image",
)


@pytest.fixture(scope="session")
def black_image_bytes() -> bytes:
    # Should be small, ~1000 bytes
    image = Image.new("L", (640, 640))
    with BytesIO() as f:
        image.save(f, "webp", quality=0, method=0)
        data = f.getvalue()

    # Happy-path uploads must clear the minimum filesize, otherwise they fail
    # for the wrong reason in every test that uses this fixture.
    assert len(data) >= MIN_FILESIZE
    return data


@pytest.fixture
def image(black_image_bytes: bytes) -> UploadFile:
    return UploadFile(
        BytesIO(black_image_bytes),
        # Filename is required for uploads. Omitting will fail with
        # `Value error, Expected UploadFile, received: <class 'str'>`.
        filename="image.webp",
        size=len(black_image_bytes),
        headers=Headers({"Content-Type": "image/webp"}),
    )
