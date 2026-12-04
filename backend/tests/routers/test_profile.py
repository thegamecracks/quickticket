"""Tests for profile routes."""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from quickticket.models import (
    Address,
    AddressID,
    Organization,
    OrganizationID,
    OrganizationMember,
    OrganizationMemberPermissions,
    Point,
    User,
    UserID,
)
from tests.conftest import AuthController, assert_validation_error, isoformat

USER_A_ID = UserID(UUID("11111111-1111-4111-8111-111111111111"))
USER_B_ID = UserID(UUID("22222222-2222-4222-8222-222222222222"))

ADDRESS_A1_ID = AddressID(UUID("00000000-0000-4000-8000-000000000001"))
ADDRESS_A2_ID = AddressID(UUID("00000000-0000-4000-8000-000000000002"))
ADDRESS_B1_ID = AddressID(UUID("00000000-0000-4000-8000-000000000003"))
MISSING_ADDRESS_ID = AddressID(UUID("00000000-0000-0000-0000-000000000000"))

ORGANIZATION_A_ID = OrganizationID(UUID("00000000-0000-4000-8000-000000000011"))
ORGANIZATION_B_ID = OrganizationID(UUID("00000000-0000-4000-8000-000000000012"))
ORGANIZATION_C_ID = OrganizationID(UUID("00000000-0000-4000-8000-000000000013"))

PROFILE_COLLECTION_PATHS = [
    "/api/profile/@me/addresses",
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
        await session.delete_all(auth.user.addresses)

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


def address_payload(address: Address) -> dict[str, object]:
    """Return the wire shape of a saved address."""
    return {
        "id": str(address.id),
        "display_name": address.display_name,
        "location_coords": address.location_coords.model_dump(),
        "created_at": isoformat(address.created_at),
    }


def new_address_payload(**overrides: object) -> dict[str, object]:
    """Build a valid create-address payload, with optional field overrides."""
    payload: dict[str, object] = {
        "display_name": "Testville Community Centre",
        "location_coords": {"lat": 45.4215, "lng": -75.6972},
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


async def seed_addresses(
    make_session: async_sessionmaker[AsyncSession],
    user: User,
    other_user: User,
) -> tuple[Address, Address, Address]:
    """Seed two addresses for the user and one for the other user.

    The addresses are returned in the order the route should return them:
    ``created_at`` ascending. The insertion and ID orders deliberately disagree
    with that order, so a result without ordering cannot satisfy the assertion.

    """
    address_a2 = Address(
        id=ADDRESS_A2_ID,
        user_id=user.id,
        display_name="Work",
        location_coords=Point(lat=45.5, lng=-75.7),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    address_a1 = Address(
        id=ADDRESS_A1_ID,
        user_id=user.id,
        display_name="Home",
        location_coords=Point(lat=45.4, lng=-75.6),
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    other_address = Address(
        id=ADDRESS_B1_ID,
        user_id=other_user.id,
        display_name="Other Place",
        location_coords=Point(lat=46.8, lng=-71.2),
        created_at=datetime(2026, 1, 3, tzinfo=UTC),
    )
    async with make_session.begin() as session:
        session.add_all([address_a1, address_a2, other_address])
    return address_a2, address_a1, other_address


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
        permissions=OrganizationMemberPermissions.OWNER,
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
    await seed_addresses(make_session, user, other_user)
    await seed_organization_members(make_session, user, other_user)

    response = await client.get("/api/profile/@me")
    assert response.status_code == 200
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
    assert response.json() == []


async def test_profile_addresses_returns_only_current_user_in_created_order(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    address_a2, address_a1, _ = await seed_addresses(make_session, user, other_user)

    response = await client.get("/api/profile/@me/addresses")
    assert response.status_code == 200
    assert response.json() == [address_payload(address_a2), address_payload(address_a1)]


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
    assert response.json() == [
        membership_payload(membership_b),
        membership_payload(membership_c),
        membership_payload(membership_a),
    ]


@pytest.mark.parametrize(
    ("method", "path", "json"),
    [
        ("POST", "/api/profile/@me/addresses", new_address_payload()),
        ("GET", f"/api/profile/@me/addresses/{ADDRESS_A1_ID}", None),
        ("PATCH", f"/api/profile/@me/addresses/{ADDRESS_A1_ID}", {"display_name": "Other Place"}),
        ("DELETE", f"/api/profile/@me/addresses/{ADDRESS_A1_ID}", None),
    ],
)
async def test_profile_address_routes_unauthenticated(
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


async def test_create_profile_address(
    user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    payload = new_address_payload()

    response = await client.post("/api/profile/@me/addresses", json=payload)

    assert response.status_code == 201
    data = response.json()

    assert set(data) == {"id", "created_at", "display_name", "location_coords"}
    assert data["created_at"] is not None
    assert data["display_name"] == payload["display_name"]
    assert data["location_coords"] == payload["location_coords"]
    assert response.headers["location"] == f"https://test/api/profile/@me/addresses/{data['id']}"

    async with make_session.begin() as session:
        address = await session.get(Address, UUID(data["id"]))
        assert address is not None
        assert address.user_id == user.id
        assert address_payload(address) == data


async def test_create_profile_address_rejects_user_id(
    user: User,
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/profile/@me/addresses",
        json=new_address_payload(user_id=str(user.id)),
    )

    assert_validation_error(
        response,
        loc=["body", "user_id"],
        error_type="extra_forbidden",
        msg_contains="Extra inputs",
    )


@pytest.mark.parametrize("field", ["display_name", "location_coords"])
async def test_create_profile_address_requires_field(
    client: AsyncClient,
    field: str,
) -> None:
    payload = new_address_payload()
    del payload[field]

    response = await client.post("/api/profile/@me/addresses", json=payload)

    assert_validation_error(
        response,
        loc=["body", field],
        error_type="missing",
        msg_contains="Field required",
    )


async def test_create_profile_address_rejects_blank_name(client: AsyncClient) -> None:
    response = await client.post(
        "/api/profile/@me/addresses",
        json=new_address_payload(display_name="   "),
    )

    assert_validation_error(
        response,
        loc=["body", "display_name"],
        error_type="too_short",
        msg_contains="at least 3 items",
    )


async def test_create_profile_address_rejects_long_field(client: AsyncClient) -> None:
    response = await client.post(
        "/api/profile/@me/addresses",
        json=new_address_payload(display_name="a" * 129),
    )

    assert_validation_error(
        response,
        loc=["body", "display_name"],
        error_type="too_long",
        msg_contains="at most 128 items",
    )


async def test_get_profile_address(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    address_a1, _, _ = await seed_addresses(make_session, user, other_user)

    response = await client.get(f"/api/profile/@me/addresses/{address_a1.id}")

    assert response.status_code == 200
    assert response.json() == address_payload(address_a1)


async def test_get_profile_address_not_found(client: AsyncClient) -> None:
    response = await client.get(f"/api/profile/@me/addresses/{MISSING_ADDRESS_ID}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_get_profile_address_hides_other_user(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    _, _, other_address = await seed_addresses(make_session, user, other_user)

    response = await client.get(f"/api/profile/@me/addresses/{other_address.id}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_edit_profile_address(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    address_a1, _, _ = await seed_addresses(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/addresses/{address_a1.id}",
        json={"display_name": "New Name"},
    )

    assert response.status_code == 200
    assert response.json() == {**address_payload(address_a1), "display_name": "New Name"}

    async with make_session.begin() as session:
        updated = await session.get(Address, address_a1.id)
        assert updated is not None
        assert updated.display_name == "New Name"
        assert updated.location_coords == address_a1.location_coords


async def test_edit_profile_address_updates_coords(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    address_a1, _, _ = await seed_addresses(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/addresses/{address_a1.id}",
        json={"location_coords": {"lat": 40.0, "lng": -80.0}},
    )

    assert response.status_code == 200
    assert response.json()["location_coords"] == {"lat": 40.0, "lng": -80.0}

    async with make_session.begin() as session:
        updated = await session.get(Address, address_a1.id)
        assert updated is not None
        assert updated.location_coords == Point(lat=40.0, lng=-80.0)


async def test_edit_profile_address_requires_change(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    address_a1, _, _ = await seed_addresses(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/addresses/{address_a1.id}",
        json={},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "No fields to update"}


async def test_edit_profile_address_not_found(client: AsyncClient) -> None:
    response = await client.patch(
        f"/api/profile/@me/addresses/{MISSING_ADDRESS_ID}",
        json={"display_name": "New Name"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


async def test_edit_profile_address_hides_other_user(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    _, _, other_address = await seed_addresses(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/addresses/{other_address.id}",
        json={"display_name": "Hijacked"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}

    async with make_session.begin() as session:
        unchanged = await session.get(Address, other_address.id)
        assert unchanged is not None
        assert unchanged.display_name == other_address.display_name


async def test_edit_profile_address_rejects_user_id(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    address_a1, _, _ = await seed_addresses(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/addresses/{address_a1.id}",
        json={"user_id": str(other_user.id)},
    )

    assert_validation_error(
        response,
        loc=["body", "user_id"],
        error_type="extra_forbidden",
        msg_contains="Extra inputs",
    )


async def test_edit_profile_address_rejects_blank_field(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    address_a1, _, _ = await seed_addresses(make_session, user, other_user)

    response = await client.patch(
        f"/api/profile/@me/addresses/{address_a1.id}",
        json={"display_name": "   "},
    )

    assert_validation_error(
        response,
        loc=["body", "display_name"],
        error_type="too_short",
        msg_contains="at least 3 items",
    )


async def test_delete_profile_address(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    address_a2, address_a1, _ = await seed_addresses(make_session, user, other_user)

    response = await client.delete(f"/api/profile/@me/addresses/{address_a1.id}")

    assert response.status_code == 204
    assert response.content == b""

    listed = await client.get("/api/profile/@me/addresses")
    assert listed.status_code == 200
    assert listed.json() == [address_payload(address_a2)]

    async with make_session.begin() as session:
        assert (await session.get(Address, address_a1.id)) is None

    repeated = await client.delete(f"/api/profile/@me/addresses/{address_a1.id}")
    assert repeated.status_code == 404
    assert repeated.json() == {"detail": "Not found"}


async def test_delete_profile_address_hides_other_user(
    user: User,
    other_user: User,
    client: AsyncClient,
    make_session: async_sessionmaker[AsyncSession],
) -> None:
    _, _, other_address = await seed_addresses(make_session, user, other_user)

    response = await client.delete(f"/api/profile/@me/addresses/{other_address.id}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}

    async with make_session.begin() as session:
        assert (await session.get(Address, other_address.id)) is not None
