"""Tests for profile routes."""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import (
    Location,
    LocationID,
    Organization,
    OrganizationID,
    OrganizationMember,
    OrganizationMemberPermissions,
    Point,
    User,
    UserID,
)
from tests.fixtures.assertions import assert_validation_error
from tests.fixtures.auth import AuthController
from tests.fixtures.time import isoformat

USER_A_ID = UserID(UUID("11111111-1111-4111-8111-111111111111"))
USER_B_ID = UserID(UUID("22222222-2222-4222-8222-222222222222"))

HOME_LOCATION_ID = LocationID(UUID("00000000-0000-4000-8000-000000000001"))
WORK_LOCATION_ID = LocationID(UUID("00000000-0000-4000-8000-000000000002"))
OTHER_LOCATION_ID = LocationID(UUID("00000000-0000-4000-8000-000000000003"))
MISSING_LOCATION_ID = LocationID(UUID("00000000-0000-0000-0000-000000000000"))

ORGANIZATION_A_ID = OrganizationID(UUID("00000000-0000-4000-8000-000000000011"))
ORGANIZATION_B_ID = OrganizationID(UUID("00000000-0000-4000-8000-000000000012"))
ORGANIZATION_C_ID = OrganizationID(UUID("00000000-0000-4000-8000-000000000013"))

PROFILE_COLLECTION_PATHS = [
    "/api/profile/@me/locations",
    "/api/profile/@me/organizations/members",
]


@pytest.fixture
async def user(
    app: FastAPI,
    auth: AuthController,
    make_session: async_sessionmaker[AsyncSession],
) -> User:
    assert auth.user is not None

    async with make_session.begin() as session:
        session.add(auth.user)
        auth.user.created_at = datetime(2026, 1, 1, tzinfo=UTC)
        auth.user.email = "profile.user@example.com"
        await session.delete_all(auth.user.locations)

    return auth.user


@pytest.fixture
async def other_user(make_session: async_sessionmaker[AsyncSession]) -> User:
    other_user = User(
        id=USER_B_ID,
        display_name="Other User",
        first_name="Other",
        last_name="User",
        email="other.user@example.com",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    async with make_session.begin() as session:
        session.add(other_user)
    return other_user


def location_payload(location: Location) -> dict[str, object]:
    """Return the wire shape of a saved location."""
    return {
        "id": str(location.id),
        "display_name": location.display_name,
        "location_coords": location.location_coords.model_dump(),
        "formatted_address": location.formatted_address,
        "created_at": isoformat(location.created_at),
    }


def new_location_payload(**overrides: object) -> dict[str, object]:
    """Build a valid create-location payload, with optional field overrides."""
    payload: dict[str, object] = {
        "display_name": "Testville Community Centre",
        "location_coords": {"lat": 45.4215, "lng": -75.6972},
        "formatted_address": "123 Testville Road, Testville, ON K1A 0A1, Canada",
    }
    payload.update(overrides)
    return payload


def membership_payload(member: OrganizationMember) -> dict[str, str | int]:
    """Return the wire shape of an organization membership."""
    return {
        "organization_id": str(member.organization_id),
        "user_id": str(member.user_id),
        "permissions": int(member.permissions),
        "joined_at": isoformat(member.joined_at),
    }


async def seed_locations(
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    other_user: User,
) -> tuple[Location, Location, Location]:
    """Seed two locations for the user and one for the other user.

    The locations are returned in the order the route should return them:
    ``created_at`` ascending, which is work before home. The insertion and ID
    orders deliberately disagree with that order, so a result without ordering
    cannot satisfy the assertion.

    """
    work = Location(
        id=WORK_LOCATION_ID,
        user_id=user.id,
        display_name="Work",
        location_coords=Point(lat=45.5, lng=-75.7),
        formatted_address="500 Work Street, Testville, ON K1A 0B2, Canada",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    # One location keeps a blank formatted address, since locations saved
    # before the column existed have a blank one.
    home = Location(
        id=HOME_LOCATION_ID,
        user_id=user.id,
        display_name="Home",
        location_coords=Point(lat=45.4, lng=-75.6),
        formatted_address="",
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    other_location = Location(
        id=OTHER_LOCATION_ID,
        user_id=other_user.id,
        display_name="Other Place",
        location_coords=Point(lat=46.8, lng=-71.2),
        formatted_address="800 Other Street, Otherville, ON K1A 0D4, Canada",
        created_at=datetime(2026, 1, 3, tzinfo=UTC),
    )
    async with make_session.begin() as session:
        session.add_all([home, work, other_location])
    return work, home, other_location


async def seed_organization_members(
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    other_user: User,
) -> tuple[OrganizationMember, OrganizationMember, OrganizationMember]:
    """Seed three memberships for the user and one for the other user.

    Returns the user's memberships in the order the route should return them:
    ``joined_at`` ascending, then ``organization_id`` ascending.
    The insertion order deliberately disagrees, so a result without ordering
    cannot satisfy the assertion. The other user's membership shares an
    organization with the user's, so a dropped user filter is visible.

    """
    organizations = [
        Organization(
            id=ORGANIZATION_A_ID,
            display_name="Organization A",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        ),
        Organization(
            id=ORGANIZATION_B_ID,
            display_name="Organization B",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        ),
        Organization(
            id=ORGANIZATION_C_ID,
            display_name="Organization C",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        ),
    ]
    membership_late = OrganizationMember(
        organization_id=ORGANIZATION_A_ID,
        user_id=user.id,
        permissions=OrganizationMemberPermissions(0),
        joined_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    membership_org_c = OrganizationMember(
        organization_id=ORGANIZATION_C_ID,
        user_id=user.id,
        permissions=OrganizationMemberPermissions.OWNER,
        joined_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    membership_org_b = OrganizationMember(
        organization_id=ORGANIZATION_B_ID,
        user_id=user.id,
        # A user owns at most one organization, so only membership_org_c is
        # OWNER; see uq_organization_member_user_id_owner.
        permissions=OrganizationMemberPermissions(0),
        joined_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    other_membership = OrganizationMember(
        organization_id=ORGANIZATION_A_ID,
        user_id=other_user.id,
        permissions=OrganizationMemberPermissions.OWNER,
        joined_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    async with make_session.begin() as session:
        session.add_all(organizations)
    async with make_session.begin() as session:
        session.add_all([membership_late, membership_org_c, other_membership, membership_org_b])
    return membership_org_b, membership_org_c, membership_late


async def test_profile_me_unauthenticated(
    auth: AuthController,
    client: AsyncClient,
) -> None:
    auth.user = None

    response = await client.get("/api/profile/@me")
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


async def test_profile_me_omits_related_collections(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    await seed_locations(make_session, user, other_user)
    await seed_organization_members(make_session, user, other_user)

    response = await client.get("/api/profile/@me")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "id": str(user.id),
        "created_at": isoformat(user.created_at),
        "display_name": user.display_name,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
    }


@pytest.mark.parametrize("path", PROFILE_COLLECTION_PATHS)
async def test_profile_collection_routes_unauthenticated(
    auth: AuthController,
    client: AsyncClient,
    path: str,
) -> None:
    auth.user = None

    response = await client.get(path)
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


@pytest.mark.parametrize("path", PROFILE_COLLECTION_PATHS)
async def test_profile_collection_routes_empty(
    user: User,
    other_user: User,
    client: AsyncClient,
    path: str,
) -> None:
    response = await client.get(path)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == []


async def test_profile_locations_returns_only_current_user_in_created_order(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    work, home, _ = await seed_locations(make_session, user, other_user)

    response = await client.get("/api/profile/@me/locations")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == [location_payload(work), location_payload(home)]


async def test_profile_organization_members_returns_only_current_user(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    membership_b, membership_c, membership_a = await seed_organization_members(
        make_session,
        user,
        other_user,
    )

    response = await client.get("/api/profile/@me/organizations/members")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == [
        membership_payload(membership_b),
        membership_payload(membership_c),
        membership_payload(membership_a),
    ]


@pytest.mark.parametrize(
    ("method", "path", "json"),
    [
        ("POST", "/api/profile/@me/locations", new_location_payload()),
        ("GET", f"/api/profile/@me/locations/{HOME_LOCATION_ID}", None),
        (
            "PATCH",
            f"/api/profile/@me/locations/{HOME_LOCATION_ID}",
            {"display_name": "Other Place"},
        ),
        ("DELETE", f"/api/profile/@me/locations/{HOME_LOCATION_ID}", None),
    ],
)
async def test_profile_location_routes_unauthenticated(
    auth: AuthController,
    client: AsyncClient,
    method: str,
    path: str,
    json: dict[str, object] | None,
) -> None:
    auth.user = None

    response = await client.request(method, path, json=json)

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


async def test_create_profile_location(
    user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    payload = new_location_payload()

    response = await client.post("/api/profile/@me/locations", json=payload)

    assert response.status_code == 201
    data = response.json()

    assert set(data) == {"id", "created_at", "display_name", "location_coords", "formatted_address"}
    assert data["created_at"] is not None
    assert data["display_name"] == payload["display_name"]
    assert data["location_coords"] == payload["location_coords"]
    assert data["formatted_address"] == payload["formatted_address"]
    assert response.headers["location"] == f"https://test/api/profile/@me/locations/{data['id']}"

    async with make_session.begin() as session:
        location = await session.get(Location, UUID(data["id"]))
        assert location is not None
        assert location.user_id == user.id
        assert location_payload(location) == data


async def test_create_profile_location_with_blank_formatted_address(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/profile/@me/locations",
        json=new_location_payload(formatted_address="   "),
    )

    assert response.status_code == 201
    assert response.json()["formatted_address"] == ""


async def test_create_profile_location_rejects_user_id(
    user: User,
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/profile/@me/locations",
        json=new_location_payload(user_id=str(user.id)),
    )

    assert_validation_error(
        response,
        loc=["body", "user_id"],
        error_type="extra_forbidden",
        msg_contains="Extra inputs",
    )


@pytest.mark.parametrize("field", ["display_name", "formatted_address", "location_coords"])
async def test_create_profile_location_requires_field(
    client: AsyncClient,
    field: str,
) -> None:
    payload = new_location_payload()
    del payload[field]

    response = await client.post("/api/profile/@me/locations", json=payload)

    assert_validation_error(
        response,
        loc=["body", field],
        error_type="missing",
        msg_contains="Field required",
    )


async def test_create_profile_location_rejects_blank_name(client: AsyncClient) -> None:
    response = await client.post(
        "/api/profile/@me/locations",
        json=new_location_payload(display_name="   "),
    )

    assert_validation_error(
        response,
        loc=["body", "display_name"],
        error_type="too_short",
        msg_contains="at least 3 items",
    )


async def test_create_profile_location_rejects_long_field(client: AsyncClient) -> None:
    response = await client.post(
        "/api/profile/@me/locations",
        json=new_location_payload(display_name="a" * 129),
    )

    assert_validation_error(
        response,
        loc=["body", "display_name"],
        error_type="too_long",
        msg_contains="at most 128 items",
    )


async def test_create_profile_location_rejects_long_formatted_address(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/profile/@me/locations",
        json=new_location_payload(formatted_address="a" * 257),
    )

    assert_validation_error(
        response,
        loc=["body", "formatted_address"],
        error_type="too_long",
        msg_contains="at most 256 items",
    )


async def test_create_profile_location_reached_limit(
    user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    async with make_session.begin() as session:
        session.add_all(
            [
                Location(
                    user_id=user.id,
                    display_name=f"Saved Place {i}",
                    location_coords=Point(lat=45.4, lng=-75.6),
                    formatted_address=f"{i} Saved Street, Testville, ON K1A 0A1, Canada",
                )
                for i in range(20)
            ],
        )

    response = await client.post("/api/profile/@me/locations", json=new_location_payload())

    assert response.status_code == 409
    assert response.json() == {"detail": "Reached maximum saved location limit: 20"}


async def test_create_profile_location_limit_ignores_other_users(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    async with make_session.begin() as session:
        session.add_all(
            [
                Location(
                    user_id=other_user.id,
                    display_name=f"Other Place {i}",
                    location_coords=Point(lat=45.4, lng=-75.6),
                    formatted_address=f"{i} Other Street, Testville, ON K1A 0A1, Canada",
                )
                for i in range(20)
            ],
        )

    response = await client.post("/api/profile/@me/locations", json=new_location_payload())

    assert response.status_code == 201


async def test_create_profile_location_limit_frees_slot_after_delete(
    user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    async with make_session.begin() as session:
        locations = [
            Location(
                user_id=user.id,
                display_name=f"Saved Place {i}",
                location_coords=Point(lat=45.4, lng=-75.6),
                formatted_address=f"{i} Saved Street, Testville, ON K1A 0A1, Canada",
            )
            for i in range(20)
        ]
        session.add_all(locations)

    deleted = await client.delete(f"/api/profile/@me/locations/{locations[0].id}")
    assert deleted.status_code == 204

    response = await client.post("/api/profile/@me/locations", json=new_location_payload())

    assert response.status_code == 201


async def test_get_profile_location(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    work, _, _ = await seed_locations(make_session, user, other_user)

    response = await client.get(f"/api/profile/@me/locations/{work.id}")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == location_payload(work)


async def test_get_profile_location_not_found(client: AsyncClient) -> None:
    response = await client.get(f"/api/profile/@me/locations/{MISSING_LOCATION_ID}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_get_profile_location_hides_other_user(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    _, _, other_location = await seed_locations(make_session, user, other_user)

    response = await client.get(f"/api/profile/@me/locations/{other_location.id}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_edit_profile_location(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    work, _, _ = await seed_locations(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/locations/{work.id}",
        json={"display_name": "New Name"},
    )

    assert response.status_code == 200
    assert response.json() == {**location_payload(work), "display_name": "New Name"}

    async with make_session.begin() as session:
        updated = await session.get(Location, work.id)
        assert updated is not None
        assert updated.display_name == "New Name"
        assert updated.location_coords == work.location_coords


async def test_edit_profile_location_updates_coords(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    work, _, _ = await seed_locations(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/locations/{work.id}",
        json={"location_coords": {"lat": 40.0, "lng": -80.0}},
    )

    assert response.status_code == 200
    assert response.json()["location_coords"] == {"lat": 40.0, "lng": -80.0}

    async with make_session.begin() as session:
        updated = await session.get(Location, work.id)
        assert updated is not None
        assert updated.location_coords == Point(lat=40.0, lng=-80.0)


async def test_edit_profile_location_sets_and_clears_formatted_address(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    _, home, _ = await seed_locations(make_session, user, other_user)
    assert home.formatted_address == ""

    response = await client.patch(
        f"/api/profile/@me/locations/{home.id}",
        json={"formatted_address": "9 New Road, Testville, ON K1A 0C3, Canada"},
    )

    assert response.status_code == 200
    assert response.json()["formatted_address"] == "9 New Road, Testville, ON K1A 0C3, Canada"

    response = await client.patch(
        f"/api/profile/@me/locations/{home.id}",
        json={"formatted_address": ""},
    )

    assert response.status_code == 200
    assert response.json()["formatted_address"] == ""


async def test_edit_profile_location_requires_change(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    work, _, _ = await seed_locations(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/locations/{work.id}",
        json={},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "No fields to update"}


async def test_edit_profile_location_not_found(client: AsyncClient) -> None:
    response = await client.patch(
        f"/api/profile/@me/locations/{MISSING_LOCATION_ID}",
        json={"display_name": "New Name"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_edit_profile_location_hides_other_user(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    _, _, other_location = await seed_locations(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/locations/{other_location.id}",
        json={"display_name": "Hijacked"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}

    async with make_session.begin() as session:
        unchanged = await session.get(Location, other_location.id)
        assert unchanged is not None
        assert unchanged.display_name == other_location.display_name


async def test_edit_profile_location_rejects_user_id(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    work, _, _ = await seed_locations(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/locations/{work.id}",
        json={"user_id": str(other_user.id)},
    )

    assert_validation_error(
        response,
        loc=["body", "user_id"],
        error_type="extra_forbidden",
        msg_contains="Extra inputs",
    )


async def test_edit_profile_location_rejects_blank_field(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    work, _, _ = await seed_locations(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/locations/{work.id}",
        json={"display_name": "   "},
    )

    assert_validation_error(
        response,
        loc=["body", "display_name"],
        error_type="too_short",
        msg_contains="at least 3 items",
    )


async def test_delete_profile_location(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    work, home, _ = await seed_locations(make_session, user, other_user)

    response = await client.delete(f"/api/profile/@me/locations/{home.id}")

    assert response.status_code == 204
    assert response.content == b""

    listed = await client.get("/api/profile/@me/locations")
    assert listed.status_code == 200
    assert listed.json() == [location_payload(work)]

    async with make_session.begin() as session:
        assert (await session.get(Location, home.id)) is None

    repeated = await client.delete(f"/api/profile/@me/locations/{home.id}")
    assert repeated.status_code == 404
    assert repeated.json() == {"detail": "Not found"}


async def test_delete_profile_location_hides_other_user(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    _, _, other_location = await seed_locations(make_session, user, other_user)

    response = await client.delete(f"/api/profile/@me/locations/{other_location.id}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}

    async with make_session.begin() as session:
        assert (await session.get(Location, other_location.id)) is not None
