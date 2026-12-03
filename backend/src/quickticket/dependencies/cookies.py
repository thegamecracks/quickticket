"""Manage OAuth flow cookies and forced redirect responses."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Annotated, NoReturn

from fastapi import Cookie, Depends, FastAPI, Request, Response
from fastapi.datastructures import URL
from fastapi.responses import RedirectResponse
from starlette.background import BackgroundTask

from quickticket.errors import ForcedResponse

__all__ = (
    "OAuthCookieController",
    "OAuthCookieControllerDep",
    "OAuthNonceCookie",
    "OAuthPostRedirectCookie",
    "OAuthStateCookie",
)

COOKIE_OAUTH_NONCE = "oauth-nonce"
COOKIE_OAUTH_STATE = "oauth-state"
COOKIE_OAUTH_POST_REDIRECT = "oauth-post-redirect"

OAuthNonceCookie = Cookie(
    alias=COOKIE_OAUTH_NONCE,
    description="The OAuth2 flow nonce for login.",
)
OAuthStateCookie = Cookie(
    alias=COOKIE_OAUTH_STATE,
    description="The OAuth2 flow state for login/logout.",
)
OAuthPostRedirectCookie = Cookie(
    alias=COOKIE_OAUTH_POST_REDIRECT,
    description="The URL to redirect after a successful login/logout.",
)


@dataclass(kw_only=True, repr=False)
class OAuthCookieController:
    request: Request
    response: Response

    @cached_property
    def auth_path(self) -> str:
        # Feels like a hack...
        return self.app.url_path_for("oauth_login").rpartition("/")[0]

    @property
    def app(self) -> FastAPI:
        return self.request.app

    def set_nonce(self, nonce: str, *, max_age: int) -> None:
        self.response.set_cookie(COOKIE_OAUTH_NONCE, nonce, max_age=max_age, path=self.auth_path)

    def set_state(self, state: str, *, max_age: int) -> None:
        self.response.set_cookie(COOKIE_OAUTH_STATE, state, max_age=max_age, path=self.auth_path)

    def set_post_redirect(self, url: str | URL, *, max_age: int) -> None:
        self.response.set_cookie(
            COOKIE_OAUTH_POST_REDIRECT,
            str(url),
            max_age=max_age,
            path=self.auth_path,
        )

    def delete_flow(self) -> None:
        self.response.delete_cookie(COOKIE_OAUTH_NONCE, path=self.auth_path)
        self.response.delete_cookie(COOKIE_OAUTH_STATE, path=self.auth_path)
        self.response.delete_cookie(COOKIE_OAUTH_POST_REDIRECT, path=self.auth_path)

    def delete_all(self) -> None:
        self.delete_flow()

    def force_redirect(
        self,
        url: str | URL,
        status_code: int,
        *,
        headers: Mapping[str, str] | None = None,
        background: BackgroundTask | None = None,
    ) -> NoReturn:
        response = RedirectResponse(url, status_code, headers=headers, background=background)
        raise ForcedResponse(response)


OAuthCookieControllerDep = Annotated[OAuthCookieController, Depends(OAuthCookieController)]
