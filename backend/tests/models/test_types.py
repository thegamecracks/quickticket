"""Tests for custom SQLAlchemy column types."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy import JSON, Column, ForeignKey, MetaData, Table, TypeDecorator, Uuid, text
from sqlalchemy.dialects import mysql, postgresql, sqlite
from sqlalchemy.schema import CreateTable

from quickticket.models import MoneySerializer, PointSerializer
from quickticket.models.types import MimeType, MimeTypeSerializer, TZDateTime


class MimeTypeModel(BaseModel):
    mime: MimeType


def test_bind_param_none() -> None:
    assert TZDateTime().process_bind_param(None, postgresql.dialect()) is None


def test_bind_param_naive_datetime() -> None:
    with pytest.raises(TypeError, match="tzinfo= must be set"):
        TZDateTime().process_bind_param(datetime(2026, 10, 1, 12), postgresql.dialect())  # noqa: DTZ001


def test_bind_param_aware_datetime() -> None:
    value = datetime(2026, 10, 1, 12, tzinfo=timezone(timedelta(hours=-4)))
    assert TZDateTime().process_bind_param(value, postgresql.dialect()) == datetime(2026, 10, 1, 16)  # noqa: DTZ001


def test_bind_param_date() -> None:
    value = date(2026, 10, 1)
    assert TZDateTime().process_bind_param(value, postgresql.dialect()) is value


def test_result_value_none() -> None:
    assert TZDateTime().process_result_value(None, postgresql.dialect()) is None


def test_result_value_naive_datetime() -> None:
    value = datetime(2026, 10, 1, 16)  # noqa: DTZ001
    result = TZDateTime().process_result_value(value, postgresql.dialect())
    assert isinstance(result, datetime)
    assert result == datetime(2026, 10, 1, 16, tzinfo=UTC)
    assert result.tzinfo is UTC


def test_result_value_aware_datetime() -> None:
    value = datetime(2026, 10, 1, 16, tzinfo=UTC)
    assert TZDateTime().process_result_value(value, postgresql.dialect()) is value


def test_result_value_date() -> None:
    value = date(2026, 10, 1)
    assert TZDateTime().process_result_value(value, postgresql.dialect()) is value


def test_mime_type_valid() -> None:
    """A valid value is accepted and stays a plain string for the column.

    Constructing without raising is the validation; what is left to pin is that
    the value can still be bound to the ``String`` column the serializer uses.

    """
    mime_type = MimeType("image/svg+xml")

    assert isinstance(mime_type, str)


def test_mime_type_invalid() -> None:
    with pytest.raises(ValueError, match="Invalid mime type"):
        MimeType("text/plain; charset=utf-8")


def test_mime_type_pydantic_valid() -> None:
    model = MimeTypeModel(mime="image/png")
    assert model.mime == "image/png"
    assert type(model.mime) is MimeType
    assert model.model_dump() == {"mime": "image/png"}
    assert type(model.model_dump(mode="json")["mime"]) is str


def test_mime_type_pydantic_invalid() -> None:
    with pytest.raises(ValidationError) as exc_info:
        MimeTypeModel(mime="text/plain; charset=utf-8")
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["type"] == "value_error"
    assert errors[0]["loc"] == ("mime",)
    assert "Invalid mime type" in errors[0]["msg"]


def test_mime_type_pydantic_prevalidated() -> None:
    value = MimeType("image/svg+xml")
    model = MimeTypeModel(mime=value)
    assert model.mime == value
    assert type(model.mime) is MimeType


def test_mime_type_bind_param_mime_type() -> None:
    value = MimeType("image/png")
    assert MimeTypeSerializer().process_bind_param(value, postgresql.dialect()) == value


def test_mime_type_bind_param_none() -> None:
    assert MimeTypeSerializer().process_bind_param(None, postgresql.dialect()) is None


def test_mime_type_result_value_str() -> None:
    value = "image/png"
    result = MimeTypeSerializer().process_result_value(value, postgresql.dialect())
    assert type(result) is MimeType
    assert result == value


def test_mime_type_result_value_none() -> None:
    assert MimeTypeSerializer().process_result_value(None, postgresql.dialect()) is None


@pytest.mark.parametrize("cls", [MoneySerializer, PointSerializer])
def test_type_decorator_json_dialects(cls: type[TypeDecorator]) -> None:
    serializer = cls()

    impl = serializer.load_dialect_impl(mysql.dialect())
    assert isinstance(impl, JSON)

    impl = serializer.load_dialect_impl(postgresql.dialect())
    assert isinstance(impl, postgresql.JSONB)

    # SQLite, the dialect the suite runs on, falls back to generic JSON.
    impl = serializer.load_dialect_impl(sqlite.dialect())
    assert isinstance(impl, JSON)
    assert not isinstance(impl, postgresql.JSONB)


@pytest.mark.parametrize("cls", [MoneySerializer, PointSerializer])
def test_type_decorator_round_trips_none(cls: type[TypeDecorator]) -> None:
    serializer = cls()

    assert serializer.process_bind_param(None, sqlite.dialect()) is None
    assert serializer.process_result_value(None, sqlite.dialect()) is None


def test_postgres_uuid_columns_get_uuidv7_default() -> None:
    metadata = MetaData()
    table = Table(
        "widgets",
        metadata,
        Column("id", Uuid, primary_key=True),
        Column("nullable_id", Uuid, nullable=True),
        Column("defaulted_id", Uuid, primary_key=True, server_default=text("gen_random_uuid()")),
        Column("parent_id", Uuid, ForeignKey("widgets.id"), nullable=False),
        Column("plain_id", Uuid, nullable=False),
    )

    ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    columns = {
        line.strip().split(" ", 1)[0]: line
        for line in ddl.splitlines()
        if line.strip().startswith(("id ", "nullable_id", "defaulted_id", "parent_id", "plain_id"))
    }

    assert "DEFAULT uuidv7()" in columns["id"]
    assert "DEFAULT" not in columns["nullable_id"]
    assert "DEFAULT gen_random_uuid()" in columns["defaulted_id"]
    assert "DEFAULT" not in columns["parent_id"]
    assert "DEFAULT" not in columns["plain_id"]


def test_bare_uuid_type_compiles_without_default() -> None:
    assert Uuid().compile(dialect=postgresql.dialect()) == "UUID"
