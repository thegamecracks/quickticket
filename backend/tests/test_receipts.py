"""Tests for ticket receipt rendering."""

from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest

from quickticket.models import Event, VenueID
from quickticket.receipts import format_event_time


def make_event(*, starts_at: datetime, ends_at: datetime) -> Event:
    return Event(
        venue_id=VenueID(UUID(int=0)),
        display_name="Autumn Concert",
        description="",
        category="Music",
        starts_at=starts_at,
        ends_at=ends_at,
    )


def test_event_time_omits_the_end_date_when_the_event_ends_the_same_day() -> None:
    event = make_event(
        starts_at=datetime(2026, 10, 8, 19, tzinfo=UTC),
        ends_at=datetime(2026, 10, 8, 22, tzinfo=UTC),
    )

    assert format_event_time(event) == "Thu, Oct 8, 2026, 7:00 p.m. \u2013 10:00 p.m. UTC"


def test_event_time_repeats_the_date_when_the_event_ends_on_another_day() -> None:
    event = make_event(
        starts_at=datetime(2026, 10, 8, 19, tzinfo=UTC),
        ends_at=datetime(2026, 10, 9, 1, 30, tzinfo=UTC),
    )

    assert format_event_time(event) == (
        "Thu, Oct 8, 2026, 7:00 p.m. \u2013 Fri, Oct 9, 2026, 1:30 a.m. UTC"
    )


@pytest.mark.parametrize(
    "starts_at",
    [
        datetime(2026, 10, 8, 19, tzinfo=UTC),
        datetime(2026, 10, 8, 15, tzinfo=timezone(timedelta(hours=-4))),
    ],
)
def test_event_time_is_shown_in_utc_whatever_the_stored_offset(starts_at: datetime) -> None:
    event = make_event(starts_at=starts_at, ends_at=starts_at + timedelta(hours=3))

    assert format_event_time(event) == "Thu, Oct 8, 2026, 7:00 p.m. \u2013 10:00 p.m. UTC"
