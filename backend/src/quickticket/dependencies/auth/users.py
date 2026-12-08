"""Resolve users and refresh OpenID identities from session cookies."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Self, cast
from weakref import WeakValueDictionary

import anyio
from authlib.integrations.base_client import OAuthError
from fastapi import Depends, HTTPException
from joserfc.errors import ExpiredTokenError, JoseError
from sqlalchemy import select
from sqlalchemy.orm import contains_eager, load_only

from quickticket.dependencies.auth.provider import OAuth2ClientDep
from quickticket.dependencies.auth.tokens import (
    AccessToken,
    IdToken,
    TokenValidator,
    TokenValidatorDep,
)
from quickticket.dependencies.cache import SettingsDep
from quickticket.dependencies.cookies import OAuthCookieControllerDep
from quickticket.dependencies.db import AsyncSessionDep, AsyncSessionMakerDep
from quickticket.dependencies.session import CookieSessionDep
from quickticket.dependencies.state import StateDep
from quickticket.models import OpenIDIdentity, User, UserID
from quickticket.oauth import OAuth2Client
from quickticket.settings import OpenIDSettings

__all__ = (
    "OpenIDTokens",
    "OptionalIdentityAndTokensDep",
    "OptionalUserDep",
    "RegistrationController",
    "RegistrationControllerDep",
    "RequiredUserDep",
    "TokenRefresher",
    "TokenRefresherDep",
    "get_or_refresh_identity",
    "get_token_refresher",
    "get_user",
    "get_user_or_fail",
)

log = logging.getLogger(__name__)


@dataclass
class RegistrationController:
    """Own user registration and the identity's stored token state.

    The controller links an OpenID identity to a user, updates profile fields
    from the ID token, and writes the session cookie's login fields. Token
    clearing lives here too so logout and refresh failure use the same rules.
    """

    cookies: OAuthCookieControllerDep
    cookie_session: CookieSessionDep
    session: AsyncSessionDep
    make_session: AsyncSessionMakerDep
    settings: SettingsDep

    @property
    def admin_group(self) -> str | None:
        return self.openid.admin_group

    @property
    def openid(self) -> OpenIDSettings:
        assert self.settings.openid is not None
        return self.settings.openid

    async def register(
        self,
        *,
        access_token: AccessToken,  # TODO: fetch userinfo with OAuth2Client?
        expires_in: int,
        refresh_token: str,
        refresh_expires_in: int,
        id_token: IdToken,
    ) -> tuple[User, OpenIDIdentity]:
        now = datetime.now(UTC)

        # Associate the registration to an existing account if present,
        # otherwise create a new user.
        user, identity = await self.select_user_by_token(id_token)

        identity.access_token = access_token.raw
        identity.access_token_expiry = now + timedelta(seconds=expires_in)
        identity.refresh_token = refresh_token
        identity.refresh_token_expiry = now + timedelta(seconds=refresh_expires_in)
        identity.id_token = id_token.raw

        self.cookie_session.user_id = user.id
        self.cookie_session.login_at = now

        # If an exception were to be raised in a router function after this method,
        # FastAPI would replace our response object with a new response that is
        # missing our session cookie.
        #
        # However, we're using middleware to restore our headers on whichever
        # response object is actually given to the ASGI server.
        # As such, doing a force redirect is not necessary to save the session.
        # return self.cookies.force_redirect(redirect_uri, status_code)

        return user, identity

    async def persist_tokens(self, identity: OpenIDIdentity) -> None:
        """Persist an identity's token fields outside the request transaction.

        This ensures tokens get saved even when the route fails downstream.
        This can also be used with ``clear_tokens()`` to flush out outdated
        tokens after a failed refresh.

        The request-session identity is refreshed to avoid issuing a duplicate
        ``UPDATE``. This means an extra ``SELECT`` for data that we already know,
        but it's an accepted tradeoff over expunging and re-adding the identity.
        """
        access_token = identity.access_token
        access_token_expiry = identity.access_token_expiry
        refresh_token = identity.refresh_token
        refresh_token_expiry = identity.refresh_token_expiry
        id_token = identity.id_token

        async with self.make_session.begin() as session:
            persisted = await session.get(OpenIDIdentity, (identity.issuer, identity.sub))
            if persisted is None:
                log.warning("OpenID identity disappeared before tokens could be persisted")
                self.session.expunge(identity)
                return

            persisted.access_token = access_token
            persisted.access_token_expiry = access_token_expiry
            persisted.refresh_token = refresh_token
            persisted.refresh_token_expiry = refresh_token_expiry
            persisted.id_token = id_token

        attrs = [
            "access_token",
            "access_token_expiry",
            "refresh_token",
            "refresh_token_expiry",
            "id_token",
        ]
        await self.session.refresh(identity, attrs)

    async def select_user_by_token(
        self,
        token: AccessToken | IdToken,
    ) -> tuple[User, OpenIDIdentity]:
        """Get the user and OpenID identity associated with an ID or access token.

        If an ID token is passed, the user will be registered if necessary
        and their personal details will be updated.
        If an access token is passed and the user does not exist, an HTTP 401
        will be raised with their token cookies deleted to force re-authentication.

        :param token: The ID or access token linked to the user.
        :returns: The newly created or existing user.

        """
        user: User | None = None
        claims = token.claims

        identity = await self.session.scalar(
            select(OpenIDIdentity)
            .join(User, OpenIDIdentity.user)
            .where(OpenIDIdentity.issuer == claims.iss, OpenIDIdentity.sub == claims.sub)
            .options(load_only(OpenIDIdentity.user_id), contains_eager(OpenIDIdentity.user)),
        )
        if identity is not None:
            user = identity.user
            if isinstance(token, IdToken):
                self._update_openid_identity(identity, token)
                self._update_user_with_id_token(user, token)
            return user, identity

        if (email := getattr(claims, "email", None)) is not None and getattr(
            claims,
            "email_verified",
            False,
        ) is True:
            # Link email claim from either access or ID token if present
            # TODO: no guarantee two users don't share same email, prompt recommended
            user = await self.session.scalar(select(User).where(User.email == email))

        if user is not None:
            if isinstance(token, IdToken):
                log.debug("Linking new OpenID identity with ID token")
            else:
                # Access token is insufficient for RP-initiated logout.
                # We'll need to get the ID token later by doing a refresh.
                log.debug("Linking new OpenID identity with access token")

            identity = OpenIDIdentity(
                issuer=claims.iss,
                sub=claims.sub,
                user_id=user.id,
            )
            self.session.add(identity)
            return user, identity

        if isinstance(token, AccessToken):
            # User is missing from database and registration was not expected.
            # Perhaps the backend has changed databases or a sysadmin deleted the user?
            log.warning("Received access token for non-existent user (sub: %s)", claims.sub)
            self.cookies.delete_all()
            raise HTTPException(401, "Not authenticated")

        log.debug("Registering new user from ID token (sub: %s)", claims.sub)
        user = User(display_name="", first_name="", last_name="", email="")
        identity = OpenIDIdentity(issuer=claims.iss, sub=claims.sub)
        user.openid_identities.append(identity)
        self._update_openid_identity(identity, token)
        self._update_user_with_id_token(user, token)

        self.session.add(user)
        await self.session.flush()  # May flush entities outside of our dependency
        await self.session.refresh(user)  # Re-fetch attributes, including user ID

        return user, identity

    def _update_user_with_id_token(self, user: User, id_token: IdToken) -> None:
        # https://openid.net/specs/openid-connect-basic-1_0.html#rfc.section.2.5
        # Consider retrieving claims from userinfo endpoint with access token
        # "picture", "gender", "birthdate", "zoneinfo", "locale", "phone_number", "address"
        # TODO: set optional claims like locale and address
        claims = id_token.claims
        user.display_name = claims.preferred_username or claims.name
        user.first_name = claims.given_name
        user.last_name = claims.family_name
        user.email = claims.email

        groups = claims.groups
        if self.admin_group is not None:  # noqa: SIM108
            is_admin = self.admin_group in groups
        else:
            is_admin = None  # noqa: F841
        # TODO: set admin flag or enum on user

    def _update_openid_identity(self, identity: OpenIDIdentity, id_token: IdToken) -> None:
        identity.id_token = id_token.raw

    def clear_tokens(self, identity: OpenIDIdentity) -> None:
        """Clear any authorization tokens stored for this identity.

        Should be called when logging out a user.
        """
        identity.access_token = None
        identity.access_token_expiry = None
        identity.refresh_token = None
        identity.refresh_token_expiry = None
        identity.id_token = None


@dataclass(kw_only=True, repr=False)
class OpenIDTokens:
    access_token: AccessToken
    access_token_expiry: datetime
    refresh_token: str
    refresh_token_expiry: datetime
    id_token: IdToken

    @classmethod
    def from_identity(cls, identity: OpenIDIdentity, *, validator: TokenValidatorDep) -> Self:
        # Should this be simplified? Maybe intermediate Pydantic model?
        if identity.access_token is None:
            raise ValueError("Identity's access token is not set")
        if identity.access_token_expiry is None:
            raise ValueError("Identity's access token expiry is not set")
        if identity.refresh_token is None:
            raise ValueError("Identity's refresh token is not set")
        if identity.refresh_token_expiry is None:
            raise ValueError("Identity's refresh token expiry is not set")
        if identity.id_token is None:
            raise ValueError("Identity's ID token is not set")

        access_token = validator.parse_access_token(identity.access_token)
        id_token = validator.parse_id_token(identity.id_token)
        return cls(
            access_token=access_token,
            access_token_expiry=identity.access_token_expiry,
            refresh_token=identity.refresh_token,
            refresh_token_expiry=identity.refresh_token_expiry,
            id_token=id_token,
        )


class TokenRefresher:
    """Coordinate access token refreshes across concurrent requests.

    Locks are scoped to this process. Multiple webserver processes can still
    refresh the same token concurrently; fixing that requires sticky sessions
    or a queue. Locks are keyed by user ID, so every identity belonging to one
    user is serialized. This is equivalent to keying by ``(issuer, sub)`` while
    only one identity per user is supported.
    """

    _locks: WeakValueDictionary[UserID, anyio.Lock]

    def __init__(self) -> None:
        self._locks = WeakValueDictionary()

    def get_lock(self, user_id: UserID) -> anyio.Lock:
        """Return the refresh lock for a user, creating it if necessary."""
        lock = self._locks.get(user_id)
        if lock is None:
            lock = anyio.Lock()
            self._locks[user_id] = lock
        return lock

    @asynccontextmanager
    async def lock(self, user_id: UserID) -> AsyncGenerator[None]:
        """Hold the user's token refresh lock for the duration of the context."""
        # Keep a strong reference for the whole context; the registry only holds
        # weak references so idle users do not accumulate locks.
        lock = self.get_lock(user_id)
        async with lock:
            yield

    async def refresh(
        self,
        identity: OpenIDIdentity,
        *,
        validator: TokenValidator,
        client: OAuth2Client,
        registration: RegistrationController,
    ) -> OpenIDTokens | None:
        """Refresh an identity's tokens with the OpenID provider.

        The caller must hold the identity's user lock, otherwise concurrent
        requests can race to use the same refresh token.

        :param identity: The identity whose tokens to refresh.
        :param validator: The validator for the provider's new tokens.
        :param client: The client used to contact the provider.
        :param registration: The controller that registers and persists tokens.
        :returns: The refreshed tokens, or ``None`` if the refresh failed.
        """
        log.debug("Refreshing access token")
        assert identity.refresh_token is not None

        try:
            tokens = await client.refresh_token(identity.refresh_token)
        except OAuthError as e:
            if e.error == "invalid_grant":  # provider refused grant_type=refresh_token
                log.debug("OpenID session expired, re-authentication required")
            else:
                log.debug("Failed to refresh access token", exc_info=e)
            registration.clear_tokens(identity)
            return None

        try:
            access_token = validator.parse_access_token(tokens.access_token)
            id_token = validator.parse_id_token(tokens.id_token)
        except JoseError as e:
            # This suggests conflicting configuration,
            # perhaps incorrect system time or outdated JWKs?
            log.warning("OpenID returned invalid tokens", exc_info=e)
            return None

        _, identity = await registration.register(
            access_token=access_token,
            expires_in=tokens.expires_in,
            refresh_token=tokens.refresh_token,
            refresh_expires_in=tokens.refresh_expires_in,
            id_token=id_token,
        )
        await registration.persist_tokens(identity)
        return OpenIDTokens.from_identity(identity, validator=validator)


async def get_token_refresher(state: StateDep) -> TokenRefresher:
    """Return the app-wide token refresher, creating it on first use."""
    refresher = cast(TokenRefresher | None, getattr(state, "token_refresher", None))
    if refresher is None:
        refresher = TokenRefresher()
        state.token_refresher = refresher
    return refresher


TokenRefresherDep = Annotated[TokenRefresher, Depends(get_token_refresher)]


async def get_or_refresh_identity(
    validator: TokenValidatorDep,
    client: OAuth2ClientDep,
    cookie_session: CookieSessionDep,
    session: AsyncSessionDep,
    registration: RegistrationControllerDep,
    refresher: TokenRefresherDep,
) -> tuple[OpenIDIdentity, OpenIDTokens] | tuple[None, None]:
    """Attempt to return a valid access token from the user's cookies.

    If the access token is invalid and a refresh token is present,
    the server will attempt to fetch new tokens from the OpenID provider.
    If this fails, the token cookies will be marked for deletion.

    """
    if cookie_session.user_id is None:
        return None, None

    # Lock by user ID because the identity's issuer and subject are not known
    # until after the query below. This serializes identity resolution (and thus
    # refreshes) for every identity the user has; the code currently supports
    # one identity per user.
    async with refresher.lock(cookie_session.user_id):
        # TODO: only works with one IdP identity
        identity = await session.scalar(
            select(OpenIDIdentity)
            .where(OpenIDIdentity.user_id == cookie_session.user_id)
            .order_by(OpenIDIdentity.issuer),
        )
        if identity is None:
            return None, None

        try:
            tokens = OpenIDTokens.from_identity(identity, validator=validator)
        except ExpiredTokenError:
            log.debug("Ignoring expired tokens")
        except (JoseError, ValueError) as e:
            log.debug("Ignoring invalid tokens", exc_info=e)
        else:
            return identity, tokens

        if identity.refresh_token is None:
            registration.clear_tokens(identity)
            return None, None

        tokens = await refresher.refresh(
            identity,
            validator=validator,
            client=client,
            registration=registration,
        )
        if tokens is None:
            registration.clear_tokens(identity)
            # Persist the cleared tokens independently so a downstream exception
            # does not roll them back and cause dead tokens to be retried.
            await registration.persist_tokens(identity)
            return None, None

        return identity, tokens


async def get_user(
    cookie_session: CookieSessionDep,
    session: AsyncSessionDep,
    identity_tokens: OptionalIdentityAndTokensDep,
) -> User | None:
    identity, _ = identity_tokens
    if identity is None:
        # Not logged in or login expired at IdP
        cookie_session.clear_login()
        return None

    assert cookie_session.user_id is not None
    return await session.get(User, cookie_session.user_id)


async def get_user_or_fail(user: OptionalUserDep) -> User:
    if user is None:
        # This dependency may be used in unsafe routes where the body/method is required.
        # We cannot redirect the user to login without losing their body/method,
        # and we cannot redirect the user to POST /auth/login, so we must return 401.
        raise HTTPException(401, "Not authenticated")
    return user


# TODO: awkward to unpack values, should be separate dependencies
OptionalIdentityAndTokensDep = Annotated[
    tuple[OpenIDIdentity, OpenIDTokens] | tuple[None, None],
    Depends(get_or_refresh_identity),
]
OptionalUserDep = Annotated[User | None, Depends(get_user)]
RegistrationControllerDep = Annotated[RegistrationController, Depends(RegistrationController)]
RequiredUserDep = Annotated[User, Depends(get_user_or_fail)]
