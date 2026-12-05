"""Get 6-character unique IDs for URL slugs."""

from __future__ import annotations

import re
import secrets
from collections.abc import Sequence
from typing import TYPE_CHECKING, Annotated, Any, cast
from uuid import UUID

from fastapi import HTTPException
from pydantic import AfterValidator
from sqlalchemy import select
from sqlalchemy.orm.interfaces import ORMOption

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from quickticket.models.base import Base

__all__ = (
    "PUBLIC_ID_ALPHABET",
    "PUBLIC_ID_LENGTH",
    "EntityRef",
    "generate_public_id",
    "get_by_entity_ref",
)

# params for public id (allowed charset, regex, & length of slug)
PUBLIC_ID_LENGTH = 6
PUBLIC_ID_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_PUBLIC_ID_PATTERN = re.compile(rf"^[0-9A-Za-z]{{{PUBLIC_ID_LENGTH}}}$")


def generate_public_id() -> str:
    """Generate a 6-character public identifier."""
    return "".join(secrets.choice(PUBLIC_ID_ALPHABET) for _ in range(PUBLIC_ID_LENGTH))


def _validate_entity_ref(value: str) -> str:
    """Validate a public ID or UUID string."""
    normalized = value.strip()
    if _PUBLIC_ID_PATTERN.fullmatch(normalized):
        return normalized

    try:
        UUID(normalized)
    except ValueError:
        raise ValueError("must be a 6-character public ID or a UUID") from None
    return normalized


EntityRef = Annotated[str, AfterValidator(_validate_entity_ref)]


async def get_by_entity_ref[T: "Base"](
    session: AsyncSession,
    model: type[T],
    ref: str,
    *,
    options: Sequence[ORMOption] = (),
) -> T:
    """Load an entity by public ID, falling back to UUID just in case."""
    columns = cast(Any, model)
    if _PUBLIC_ID_PATTERN.fullmatch(ref):
        condition = columns.public_id == ref
    else:
        condition = columns.id == UUID(ref)

    entity = await session.scalar(select(model).where(condition).options(*options))
    if entity is None:
        raise HTTPException(404, "Not found")
    return entity
