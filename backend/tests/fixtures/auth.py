"""Fixtures that fake the authenticated user for app requests."""

from dataclasses import dataclass

import pytest

from quickticket.dependencies.db import AsyncSessionDep
from quickticket.models import User

__all__ = (
    "AuthController",
    "auth",
)


@dataclass(kw_only=True)
class AuthController:
    """The authenication fake used by the app fixture.

    When enabled (the default), dependencies on OptionalUserDep will return
    :attr:`user` regardless of authentication headers/cookies, so tests don't
    need to pass cookies in.

    """

    enabled: bool = True
    """Whether authentication faking is enabled."""

    user: User | None = None
    """The currently authenticated user. Can be mutated in-place."""

    async def get_user(self, session: AsyncSessionDep) -> User | None:
        if not self.enabled:
            raise NotImplementedError  # TODO: resolve get_user() with FastAPI's DI framework
        if self.user is None:
            return None
        return await session.get(User, self.user.id)


@pytest.fixture
def auth() -> AuthController:
    return AuthController()
