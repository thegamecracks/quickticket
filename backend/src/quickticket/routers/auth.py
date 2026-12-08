"""Authentication routes for OpenID login and logout."""

import logging
from datetime import timedelta
from typing import Annotated, NoReturn

from authlib.common.security import generate_token
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from joserfc.errors import JoseError

from quickticket.dependencies.auth import (
    OAuth2ClientDep,
    OptionalIdentityAndTokensDep,
    OptionalUserDep,
    PostRedirectUriDep,
    RedirectUriDep,
    RegistrationControllerDep,
    TokenValidatorDep,
)
from quickticket.dependencies.cache import CacheDep
from quickticket.dependencies.cookies import (
    OAuthCookieControllerDep,
    OAuthNonceCookie,
    OAuthStateCookie,
)
from quickticket.dependencies.http_cache import CacheControlDep
from quickticket.dependencies.session import CookieSessionDep
from quickticket.dependencies.state import SettingsDep
from quickticket.oauth import RPLogoutUnsupported

LOGIN_EXPIRY = 1800
LOGOUT_EXPIRY = 1800
CACHE_STATE_TO_CODE_VERIFIER = "oauth-state-{}"

router = APIRouter(tags=["Authentication"])
log = logging.getLogger(__name__)


# https://docs.authlib.org/en/latest/oauth2/client/http/index.html#oidc-session
@router.post(
    "/login",
    response_model=None,
    responses={303: {"description": "The user is being redirected."}},
    status_code=303,
)
async def oauth_login(
    user: OptionalUserDep,
    redirect_uri: RedirectUriDep,
    request: Request,
    client: OAuth2ClientDep,
    cache: CacheDep,
    cookies: OAuthCookieControllerDep,
) -> NoReturn:
    """Redirect the user to login at the OpenID provider.

    The access and refresh token cookies are optional.
    If a valid access token is provided or the access token can be refreshed,
    this redirects straight to ``redirect_uri``.

    """
    if user is not None:
        return cookies.force_redirect(redirect_uri, 303)

    # Proof Key for Code Exchange (PKCE)
    code_verifier = generate_token(48)
    # https://openid.net/specs/openid-connect-core-1_0.html#rfc.section.2
    # Nonce to be stored in ID token to prevent replay attacks
    nonce = generate_token()

    url, state = client.create_authorization_url(
        code_verifier=code_verifier,
        nonce=nonce,
        redirect_uri=request.url_for("oauth_post_login"),
    )

    cache_key = CACHE_STATE_TO_CODE_VERIFIER.format(state)
    await cache.set(cache_key, code_verifier, expiry=timedelta(seconds=LOGIN_EXPIRY))

    # https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Cookies
    # https://auth0.com/blog/demystifying-oauth-security-state-vs-nonce-vs-pkce/
    cookies.set_nonce(nonce, max_age=LOGIN_EXPIRY)
    cookies.set_state(state, max_age=LOGIN_EXPIRY)
    cookies.set_post_redirect(redirect_uri, max_age=LOGIN_EXPIRY)
    return cookies.force_redirect(url, 303)


@router.get(
    "/post-login",
    responses={
        303: {"description": "The user successfully logged in."},
        400: {"description": "The token exchange is invalid."},
    },
    status_code=303,
)
async def oauth_post_login(
    # Required
    state_query: Annotated[
        str,
        Query(
            alias="state",
            description="The OAuth2 flow state to validate against the cookie.",
        ),
    ],
    state_cookie: Annotated[str, OAuthStateCookie],
    nonce_cookie: Annotated[str, OAuthNonceCookie],
    # Dependencies
    cache: CacheDep,
    client: OAuth2ClientDep,
    request: Request,
    validator: TokenValidatorDep,
    registration: RegistrationControllerDep,
    # Optional
    redirect_uri: PostRedirectUriDep,
) -> RedirectResponse:
    if state_query != state_cookie:
        # Cross-site request forgery
        log.debug("?state= query mismatch with state cookie, possible CSRF")
        raise HTTPException(400, "Invalid or expired state")

    cache_key = CACHE_STATE_TO_CODE_VERIFIER.format(state_query)
    code_verifier = await cache.pop(cache_key)
    if code_verifier is None:
        log.debug("Code verifier missing from cache")
        raise HTTPException(400, "Invalid or expired state")

    assert isinstance(code_verifier, str)
    tokens = await client.fetch_token(
        authorization_response=str(request.url),
        code_verifier=code_verifier,
        redirect_uri=request.url_for("oauth_post_login"),
    )

    try:
        access_token = validator.parse_access_token(tokens.access_token)
        id_token = validator.parse_id_token(tokens.id_token)
    except JoseError as e:
        log.debug("OpenID returned invalid tokens", exc_info=e)
        raise HTTPException(400, "OpenID returned invalid tokens") from e

    if id_token.claims.nonce != nonce_cookie:
        log.debug(
            "ID token nonce does not match nonce cookie (%r != %r)",
            id_token.claims.nonce,
            nonce_cookie,
        )
        raise HTTPException(400, "OpenID returned invalid tokens")

    # log.debug("Logging in user with ID token: %s", id_token.model_dump_json())

    await registration.register(
        access_token=access_token,
        expires_in=tokens.expires_in,
        refresh_token=tokens.refresh_token,
        refresh_expires_in=tokens.refresh_expires_in,
        id_token=id_token,
    )
    registration.cookies.delete_flow()  # cleanup state, nonce, and post-redirect
    return RedirectResponse(redirect_uri, 303)


@router.get("/validate", deprecated=True)
async def oauth_validate(
    settings: SettingsDep,
    identity_tokens: OptionalIdentityAndTokensDep,
    cache: CacheControlDep,
) -> dict[str, object]:
    """Verify authentication and return the decoded access token."""
    cache.no_store()
    if not settings.frontend.builtin:
        raise HTTPException(404)

    _, tokens = identity_tokens
    if tokens is None:
        raise HTTPException(401, "Not authenticated")

    return {"access_token": tokens.access_token}


@router.post(
    "/logout",
    response_model=None,
    responses={
        303: {"description": "The user is being redirected."},
        307: {"description": "The user is being redirected."},
    },
)
async def oauth_logout(
    # Dependencies
    client: OAuth2ClientDep,
    request: Request,
    registration: RegistrationControllerDep,
    identity_tokens: OptionalIdentityAndTokensDep,
    cookies: OAuthCookieControllerDep,
    cookie_session: CookieSessionDep,
    # Optional
    redirect_uri: RedirectUriDep,
) -> NoReturn:
    """Redirect the user to logout at the OpenID provider.

    If no access token is provided, this redirects straight to ``redirect_uri``.
    If the provider does not support RP-initiated logout, this clears your
    login cookies immediately and then redirects to ``redirect_uri``.

    """
    identity, _ = identity_tokens
    id_token_hint = None
    if identity is not None:  # Token can be expired/invalid
        id_token_hint = await identity.awaitable_attrs.id_token

    try:
        url, state = client.create_logout_url(
            id_token_hint=id_token_hint,
            post_logout_redirect_uri=str(request.url_for("oauth_post_logout")),
        )
    except RPLogoutUnsupported:
        # Can't ask user to logout on the OpenID provider
        _mark_user_as_logged_out(registration, identity_tokens, cookies, cookie_session)
        return cookies.force_redirect(redirect_uri, 307)

    cookies.set_state(state, max_age=LOGOUT_EXPIRY)
    cookies.set_post_redirect(redirect_uri, max_age=LOGOUT_EXPIRY)
    return cookies.force_redirect(url, 303)


@router.get(
    "/post-logout",
    response_model=None,
    responses={
        307: {"description": "The user successfully logged out."},
        400: {"description": "The state is invalid."},
    },
    status_code=307,
)
async def oauth_post_logout(
    # Required
    state_query: Annotated[
        str,
        Query(
            alias="state",
            description="The OAuth2 flow state to validate against the cookie.",
        ),
    ],
    state_cookie: Annotated[str, OAuthStateCookie],
    # Dependencies
    registration: RegistrationControllerDep,
    identity_tokens: OptionalIdentityAndTokensDep,
    cookies: OAuthCookieControllerDep,
    cookie_session: CookieSessionDep,
    # Optional
    redirect_uri: PostRedirectUriDep,
) -> NoReturn:
    if state_query != state_cookie:
        # Cross-site request forgery
        log.debug("?state= query mismatch with state cookie, possible CSRF")
        raise HTTPException(400, "Invalid or expired state")

    _mark_user_as_logged_out(registration, identity_tokens, cookies, cookie_session)
    return cookies.force_redirect(redirect_uri, 307)


def _mark_user_as_logged_out(
    registration: RegistrationControllerDep,
    identity_tokens: OptionalIdentityAndTokensDep,
    cookies: OAuthCookieControllerDep,
    cookie_session: CookieSessionDep,
) -> None:
    # This does not coordinate with TokenRefresher: a refresh already in flight
    # can re-persist tokens after this clears them. Fixing that requires
    # deciding whether logout waits for in-flight refreshes or whether refreshes
    # respect a revocation marker.
    cookies.delete_all()
    cookie_session.clear_login()

    identity, _ = identity_tokens
    if identity is not None:
        registration.clear_tokens(identity)
