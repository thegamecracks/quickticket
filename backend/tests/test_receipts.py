"""Tests for ticket receipt rendering."""

from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest

from quickticket.models import Event, OrganizationID, Point, Venue, VenueID
from quickticket.receipts import format_event_time, venue_directions_url


def make_event(*, starts_at: datetime, ends_at: datetime) -> Event:
    return Event(
        venue_id=VenueID(UUID(int=0)),
        display_name="Autumn Concert",
        description="",
        category="Music",
        starts_at=starts_at,
        ends_at=ends_at,
    )


def make_venue(*, location_coords: Point | None) -> Venue:
    return Venue(
        organization_id=OrganizationID(UUID(int=0)),
        display_name="Éclair Events",
        description="",
        category="",
        location_name="88 Granville St.",
        location_coords=location_coords,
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


def test_directions_url_points_at_the_venue_coordinates() -> None:
    venue = make_venue(location_coords=Point(lat=42.9694548, lng=-81.2127519))

    assert venue_directions_url(venue) == (
        "https://www.google.com/maps/dir/?api=1&destination=42.9694548,-81.2127519"
    )


def test_directions_url_is_absent_for_a_virtual_venue() -> None:
    assert venue_directions_url(make_venue(location_coords=None)) is None
