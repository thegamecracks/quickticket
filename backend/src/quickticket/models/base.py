"""Declarative base and shared column types for ORM models."""

from collections.abc import Mapping
from datetime import datetime
from typing import ClassVar

from sqlalchemy import MetaData, Uuid
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase, MappedAsDataclass

from quickticket.models.money import Money, MoneySerializer
from quickticket.models.types import (
    EventID,
    LocationID,
    MimeType,
    MimeTypeSerializer,
    NotificationID,
    OrganizationID,
    Point,
    PointSerializer,
    PurchaseOrderID,
    StorageObjectID,
    StorageProviderID,
    TicketID,
    TZDateTime,
    UserID,
    VenueID,
)

__all__ = ("Base",)

convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata_obj = MetaData(naming_convention=convention)


class Base(AsyncAttrs, MappedAsDataclass, DeclarativeBase, kw_only=True, repr=False):
    metadata = metadata_obj
    # https://docs.sqlalchemy.org/en/21/core/custom_types.html#linking-python-uuid-uuid-to-the-custom-type-for-orm-mappings
    type_annotation_map: ClassVar[Mapping[type, object]] = {
        datetime: TZDateTime,
        MimeType: MimeTypeSerializer,
        Money: MoneySerializer,
        Point: PointSerializer,
    }
    type_annotation_map.update(
        {
            LocationID: Uuid,
            EventID: Uuid,
            NotificationID: Uuid,
            OrganizationID: Uuid,
            PurchaseOrderID: Uuid,
            StorageObjectID: Uuid,
            StorageProviderID: Uuid,
            TicketID: Uuid,
            UserID: Uuid,
            VenueID: Uuid,
        },
    )  # ty: ignore[no-matching-overload]
