"""Tests for application exception formatting and validation."""

from collections.abc import Callable
from uuid import UUID

import pytest

from quickticket.errors import (
    FileSizeExceeded,
    FileSizeTooSmall,
    ImageDimensionsExceeded,
    ImageDimensionsTooSmall,
    ORMEntityNotFound,
    UnauthorizedUser,
)
from quickticket.models import User, Venue


def test_orm_entity_not_found_formats_single_identifier() -> None:
    ident = UUID("00000000-0000-0000-0000-000000000001")

    exc = ORMEntityNotFound(Venue, ident)

    assert exc.entity is Venue
    assert exc.ident == ident
    assert str(exc) == f"Venue not found: {ident}"


def test_orm_entity_not_found_formats_composite_identifier() -> None:
    ident = (
        UUID("00000000-0000-0000-0000-000000000001"),
        UUID("00000000-0000-0000-0000-000000000002"),
    )

    exc = ORMEntityNotFound(Venue, ident)

    assert exc.entity is Venue
    assert exc.ident == ident
    assert str(exc) == f"Venue not found: ({ident[0]}, {ident[1]})"


MIN_SIZE = (128, 128)
MAX_SIZE = (6684, 6684)


@pytest.mark.parametrize(
    "size",
    [
        (0, 0),
        (127, 128),
        (128, 127),
        (64, 640),
        # Width is within bounds, so a lexicographic comparison would accept this
        (200, 64),
    ],
)
def test_image_dimensions_too_small_raise_if_below(size: tuple[int, int]) -> None:
    with pytest.raises(ImageDimensionsTooSmall) as exc_info:
        ImageDimensionsTooSmall.raise_if_below(size, min_size=MIN_SIZE)

    exc = exc_info.value
    assert exc.size == size
    assert exc.min_size == MIN_SIZE
    assert str(exc) == f"Image dimensions too small: {size[0]}x{size[1]} < 128x128"


@pytest.mark.parametrize(
    "size",
    [
        (128, 128),
        (129, 128),
        (128, 129),
        (200, 128),
        (6684, 6684),
    ],
)
def test_image_dimensions_too_small_accepts(size: tuple[int, int]) -> None:
    ImageDimensionsTooSmall.raise_if_below(size, min_size=MIN_SIZE)


@pytest.mark.parametrize(
    "size",
    [
        (6685, 6684),
        (6684, 6685),
        (8192, 8192),
        (0, 8192),
        # Width is within bounds, so a lexicographic comparison would accept this
        (128, 6685),
    ],
)
def test_image_dimensions_exceeded_raise_if_above(size: tuple[int, int]) -> None:
    with pytest.raises(ImageDimensionsExceeded) as exc_info:
        ImageDimensionsExceeded.raise_if_above(size, max_size=MAX_SIZE)

    exc = exc_info.value
    assert exc.size == size
    assert exc.max_size == MAX_SIZE
    assert str(exc) == f"Image dimensions too large: {size[0]}x{size[1]} > 6684x6684"


@pytest.mark.parametrize(
    "size",
    [
        (6684, 6684),
        (6683, 6684),
        (6684, 6683),
        (128, 6684),
        (128, 128),
    ],
)
def test_image_dimensions_exceeded_accepts(size: tuple[int, int]) -> None:
    ImageDimensionsExceeded.raise_if_above(size, max_size=MAX_SIZE)


@pytest.mark.parametrize(
    ("raise_if", "value"),
    [
        (ImageDimensionsTooSmall.raise_if_below, (128, 128)),
        (ImageDimensionsExceeded.raise_if_above, (128, 128)),
        (FileSizeTooSmall.raise_if_below, 1024),
        (FileSizeExceeded.raise_if_above, 1024),
    ],
)
def test_limits_reject_a_positional_limit(raise_if: Callable[..., None], value: object) -> None:
    """A mis-ordered positional limit fails instead of comparing against itself.

    Each ``raise_if`` takes a value and the limit to check it against, and the
    two have the same shape, so a positional call could silently compare the
    value with itself and never raise.

    """
    with pytest.raises(TypeError):
        raise_if(value, value)


def test_unauthorized_user_formats_message() -> None:
    user = User(
        display_name="Test User",
        first_name="Test",
        last_name="User",
        email="test.user@example.com",
    )

    exc = UnauthorizedUser(user)

    assert exc.user is user
    assert str(exc) == f"User ({user.id}) is unauthorized"


def test_file_size_too_small_treats_unknown_size_as_zero() -> None:
    with pytest.raises(FileSizeTooSmall) as exc_info:
        FileSizeTooSmall.raise_if_below(None, min_filesize=1024)

    exc = exc_info.value
    assert exc.filesize == 0
    assert exc.min_filesize == 1024
    assert str(exc) == "File size too small: 0B < 1,024B"


def test_file_size_exceeded_treats_unknown_size_as_zero() -> None:
    with pytest.raises(FileSizeExceeded) as exc_info:
        FileSizeExceeded.raise_if_above(None, max_filesize=1024)

    exc = exc_info.value
    assert exc.filesize == 0
    assert exc.max_filesize == 1024
    assert str(exc) == "File size exceeded: 0B > 1,024B"
