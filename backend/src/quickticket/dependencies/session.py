"""Cookie-backed session dependency for tracking logged-in users."""

import logging
from collections.abc import AsyncGenerator
from typing import Annotated, Self

from fastapi import Depends, Request
from pydantic import AwareDatetime, BaseModel, ValidationError, model_validator

from quickticket.models import UserID

__all__ = (
    "CookieSession",
    "CookieSessionDep",
    "get_cookie_session",
)

log = logging.getLogger(__name__)


class CookieSession(BaseModel):
    user_id: UserID | None = None
    login_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_user_id_paired_with_login_at(self) -> Self:
        if self.user_id is not None and self.login_at is not None:
            return self
        if self.user_id is not None or self.login_at is not None:
            raise ValueError("user_id and login_at must be set together")
        return self

    def clear_login(self) -> None:
        self.user_id = None
        self.login_at = None


async def get_cookie_session(request: Request) -> AsyncGenerator[CookieSession]:
    """Load the cookie session and write back only the model's fields.

    The dependency is function-scoped so this write happens before
    SessionMiddleware serializes the cookie. Malformed sessions are reset,
    and keys outside the model are discarded.
    """
    try:
        session = CookieSession.model_validate(request.session)
    except ValidationError as e:
        log.debug("Resetting malformed cookie session: %s", e)
        session = CookieSession()

    try:
        yield session
    finally:
        dumped = session.model_dump(mode="json", exclude_none=True)
        request.session.clear()
        request.session.update(dumped)


CookieSessionDep = Annotated[
    CookieSession,
    # Must be function-scoped so session is dumped before SessionMiddleware
    # serializes the session cookie.
    Depends(get_cookie_session, scope="function"),
]
