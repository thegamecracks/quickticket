"""Tests for the cookie-backed session dependency."""

from collections.abc import Callable, Mapping
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from starlette.requests import Request

from quickticket.dependencies.session import CookieSession, get_cookie_session
from quickticket.models import UserID

USER_ID = "01a232a3-6323-716e-bf08-ff9431357e0a"
LOGIN_AT = "2026-12-01T17:24:58Z"


def make_request(session: Mapping[str, Any] | None = None) -> Request:
    return Request({"type": "http", "session": dict(session or {})})


async def run_session(
    request: Request,
    mutate: Callable[[CookieSession], None] | None = None,
) -> dict[str, Any]:
    """Run the dependency over a request and return what it wrote back."""
    async with aclosing(get_cookie_session(request)) as generator:
        session = await anext(generator)
        if mutate is not None:
            mutate(session)
    return request.session


async def test_cookie_session_persists_login() -> None:
    request = make_request()

    def login(session: CookieSession) -> None:
        session.user_id = UserID(UUID(USER_ID))
        session.login_at = datetime(2026, 12, 1, 17, 24, 58, tzinfo=UTC)

    session = await run_session(request, login)
    assert session == {"user_id": USER_ID, "login_at": LOGIN_AT}


async def test_cookie_session_drops_login_after_clear() -> None:
    request = make_request({"user_id": USER_ID, "login_at": LOGIN_AT})

    session = await run_session(request, CookieSession.clear_login)
    assert session == {}


async def test_cookie_session_drops_unknown_attributes() -> None:
    """Attributes outside the model must be cleared."""
    request = make_request({"user_id": USER_ID, "login_at": LOGIN_AT, "other": "kept"})

    session = await run_session(request, CookieSession.clear_login)
    assert session == {}


async def test_cookie_session_resets_malformed_session() -> None:
    """A session pairing only one of user_id/login_at is discarded."""
    request = make_request({"user_id": USER_ID})

    session = await run_session(request)
    assert session == {}
