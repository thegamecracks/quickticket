"""Dependency for declaring how caches may reuse a route's response.

A route selects exactly one directive by calling a method on :class:`CacheControl`;
the dependency writes it to the response once the route function returns. The
single ``mode`` field makes conflicting directives unrepresentable, which matters
because ``preserve_headers`` merges headers from FastAPI's temporary response
onto the real one, turning two writers into a header such as
``no-store, private, max-age=15`` that every cache reads as ``no-store``.
"""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, Response

__all__ = (
    "ANALYTICS_SWR",
    "ANALYTICS_TTL",
    "COUNTER_TTL",
    "IMAGE_TTL",
    "LIST_SWR",
    "LIST_TTL",
    "CacheControl",
    "CacheControlDep",
    "MaxAge",
    "NoStore",
    "get_cache_control",
)

LIST_TTL = 15
"""Freshness for event, venue, and organization lists and details."""

LIST_SWR = 45
"""How long a stale list may be served while it revalidates in the background."""

COUNTER_TTL = 10
"""Freshness for an event's tickets-sold count."""

ANALYTICS_TTL = 30
"""Time to Live for organization analytics."""

ANALYTICS_SWR = 60
"""How long stale analytics may be served while revalidating."""

IMAGE_TTL = 300
"""Freshness for banner and thumbnail redirects.

Half of the presigned URL lifetime in :meth:`ImageService.get_url`, so a
redirect a client reuses cannot outlive the signature it points at.
"""


@dataclass(frozen=True, kw_only=True)
class NoStore:
    """Forbid caches from storing the response at all."""

    def __str__(self) -> str:
        return "no-store"


@dataclass(frozen=True, kw_only=True)
class MaxAge:
    """Allow caches to reuse the response for a bounded time."""

    seconds: int
    stale_while_revalidate: int | None = None
    visibility: Literal["private"] = "private"
    """Who may store the response.

    Only ``private`` is expressible: the API hands out cookies on any response,
    so a shared cache may only ever be trusted with the content-addressed images
    in the object store, which are served by a different origin.

    """

    def __str__(self) -> str:
        directives = [self.visibility, f"max-age={self.seconds}"]
        if self.stale_while_revalidate is not None:
            directives.append(f"stale-while-revalidate={self.stale_while_revalidate}")
        return ", ".join(directives)


@dataclass(kw_only=True)
class CacheControl:
    """The cache policy a route declares for its response.

    A route that declares nothing sends no ``Cache-Control`` header at all,
    rather than inheriting a default that the route author never chose.
    """

    mode: NoStore | MaxAge | None = None

    def no_store(self) -> None:
        """Forbid storing the response.

        Use for anything scoped to one user: profile, tickets, purchase orders,
        and anything else a shared cache replaying would disclose.
        """
        self.mode = NoStore()

    def cache_for(self, seconds: int, *, stale_while_revalidate: int | None = None) -> None:
        """Let clients reuse the response for the given number of seconds.

        :param seconds: How long the response stays fresh.
        :param stale_while_revalidate:
            How long a stale copy may be served while it revalidates.
        """
        self.mode = MaxAge(seconds=seconds, stale_while_revalidate=stale_while_revalidate)


async def get_cache_control(response: Response) -> AsyncGenerator[CacheControl]:
    """Collect a route's cache policy and write it to the response.

    ``scope="function"`` ends this dependency as the route function returns and
    before the response is sent, so the header lands on whichever response the
    route returns or raises into.

    Overwriting rather than appending keeps this dependency the only writer. A
    route must not set ``Cache-Control`` itself: ``preserve_headers`` would
    append both values onto the real response.
    """
    cache_control = CacheControl()
    try:
        yield cache_control
    finally:
        if cache_control.mode is not None:
            response.headers["Cache-Control"] = str(cache_control.mode)


CacheControlDep = Annotated[CacheControl, Depends(get_cache_control, scope="function")]
