"""Create and configure the QuickTicket FastAPI application."""

import importlib.metadata
import logging
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from typing import Any, cast
from uuid import UUID

from asgi_lifespan import LifespanManager
from asynctasq import AsyncTasQIntegration
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
)
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse
from fastapi_injectable import register_app
from PIL.Image import DecompressionBombError, UnidentifiedImageError
from securecookies import SecureCookiesMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware
from starlette_csrf.middleware import CSRFMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from quickticket.dependencies.db import AsyncEngineFactory, engine_factory
from quickticket.dependencies.ratelimits import apply_request_limit
from quickticket.errors import (
    EntityNotFound,
    FileProcessingError,
    ForcedResponse,
    ImageAnimationNotAccepted,
    ImageFormatNotAccepted,
    ORMEntityNotFound,
    UnauthorizedError,
)
from quickticket.logging import setup_logging
from quickticket.routers import (
    analytics,
    auth,
    events,
    notifications,
    organizations,
    payments,
    profile,
    search,
    tickets,
    venues,
    webhooks,
)
from quickticket.settings import Settings

__all__ = (
    "app",
    "create_app_for_dependency_injection",
    "create_app_from_settings",
)

_CSRF_EXMEMPT_URLS = [
    # Already mitigated by state parameter
    re.compile(r"^/api/auth/login"),
    # https://safeguard.sh/resources/blog/asvs-5-v10-6-2-forced-logout-protection
    # TODO: nusiance, but needs to be mitigated with confirmation page.
    # (remove id_token_hint= to let provider confirm)
    re.compile(r"^/api/auth/logout"),
    # Authenticated by Stripe's webhook signature, not our session cookies
    re.compile(r"^/api/webhooks/"),
]

log = logging.getLogger(__name__)


def _make_api_router() -> APIRouter:
    """Mount every domain router under its API prefix."""
    api = APIRouter()
    api.include_router(analytics.router, prefix="/organizations")
    api.include_router(auth.router, prefix="/auth")
    api.include_router(events.router, prefix="/events")
    api.include_router(notifications.router, prefix="/notifications")
    api.include_router(organizations.router, prefix="/organizations")
    api.include_router(payments.router, prefix="")
    api.include_router(profile.router, prefix="/profile")
    api.include_router(search.router, prefix="/search")
    api.include_router(tickets.router, prefix="/tickets")
    api.include_router(venues.router, prefix="/venues")
    api.include_router(webhooks.router, prefix="/webhooks")
    return api


def create_app_from_settings(settings: Settings) -> FastAPI:
    """Create the ASGI application from explicit settings.

    Tests call this directly with their own settings so logging and environment
    loading stay out of the test path; :func:`app` is the production entry point.

    :param settings: The settings used for app configuration and middleware.
    :returns: The configured FastAPI application.
    """
    if settings.log.debug:
        log.warning(
            "Starlette's debug mode is enabled. Disable in production with: BACKEND__LOG__DEBUG=0",
        )

    assert __package__ is not None
    app = FastAPI(
        lifespan=lifespan,
        title="QuickTicket",
        description="",
        version=importlib.metadata.version(__package__),
        dependencies=[
            Depends(apply_request_limit),
            Depends(store_response_object),
        ],
        root_path=settings.root_path,
        debug=settings.log.debug,
        openapi_url=settings.openapi.url,
        docs_url=settings.openapi.swagger_url,
        redoc_url=settings.openapi.redoc_url,
        # https://swagger.io/docs/open-source-tools/swagger-ui/usage/configuration/
        # set withCredentials to allow cross-origin cookies for OpenID
        swagger_ui_parameters={"withCredentials": True},
    )
    app.state.settings = settings  # dependencies/state.py
    app.include_router(_make_api_router(), prefix="/api")

    if settings.frontend.builtin:
        from quickticket import frontend  # noqa: PLC0415

        log.warning(
            "Serving minimal frontend. Disable in production with: BACKEND__FRONTEND__BUILTIN=0",
        )
        app.mount("/static", frontend.static, name="static")
        app.include_router(frontend.router)

    # Middleware in LIFO order; bottom/outermost middleware runs first
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.frontend.origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(GZipMiddleware, compresslevel=1)
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.security.trusted_proxies)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.security.allowed_hosts)

    if settings.log.profiling:
        add_profiling_middleware(app)

    # This preserves headers from FastAPI's temporary response object by transferring
    # them to the current response object. For this to work, it must wrap all other middleware
    # that may return its own response object, like the profiling response above.
    app.add_middleware(BaseHTTPMiddleware, dispatch=preserve_headers)

    session_secret = settings.security.session_secret.get_secret_value()
    if session_secret.startswith("insecure"):
        log.warning("session_secret not set, using insecure hardcoded value")

    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret,
        session_cookie="quickticket_session",
        # max_age=14 * 86400,
    )

    # https://securecookies.thearchitector.dev/securecookies.html
    # Cookie encryption should generally be the outermost middleware.
    # Any cookie middleware below this will not receive encryption.
    cookie_secrets = [s.get_secret_value() for s in settings.security.cookie_encryption_secrets]
    if cookie_secrets and cookie_secrets[0] == "Qfw1bmzNtFba8qLxYZzxtEDfgd4P58LCDKiuMezO6lU=":
        log.warning("cookie_encryption_secrets not set, using insecure hardcoded value")

    app.add_middleware(
        SecureCookiesMiddleware,
        secrets=cookie_secrets,
        cookie_httponly=True,
        cookie_secure=True,
        excluded_cookies=["csrftoken"],
    )

    # Normally SecureCSRFMiddleware would be placed above SecureCookiesMiddleware.
    # However, there are two independent bugs with this library:
    #
    # 1. excluded_cookies=[] (and included_cookies=[]) drops cookies instead of passing-through.
    # 2. cookie_httponly=True prevents the frontend from submitting the x-csrftoken header.
    #
    # Having either flag will break (Secure)CSRFMiddleware. As such, we must put this outside
    # encryption. This is an acceptable risk, since CSRF tokens are already signed.
    csrf_secret = settings.security.csrf_secret.get_secret_value()
    if csrf_secret is not None:
        if csrf_secret.startswith("insecure"):
            log.warning("csrf_secret not set, using insecure hardcoded value")
        app.add_middleware(CSRFMiddleware, secret=csrf_secret, exempt_urls=_CSRF_EXMEMPT_URLS)

    app.add_exception_handler(DecompressionBombError, handle_decompression_bomb)  # ty: ignore[invalid-argument-type]
    app.add_exception_handler(EntityNotFound, handle_entity_not_found)  # ty: ignore[invalid-argument-type]
    app.add_exception_handler(FileProcessingError, handle_file_processing_error)  # ty: ignore[invalid-argument-type]
    app.add_exception_handler(ForcedResponse, handle_forced_response)  # ty: ignore[invalid-argument-type]
    app.add_exception_handler(ImageAnimationNotAccepted, handle_image_animation_not_accepted)  # ty: ignore[invalid-argument-type]
    app.add_exception_handler(ImageFormatNotAccepted, handle_image_format_not_accepted)  # ty: ignore[invalid-argument-type]
    app.add_exception_handler(ORMEntityNotFound, handle_orm_entity_not_found)  # ty: ignore[invalid-argument-type]
    app.add_exception_handler(UnauthorizedError, handle_unauthorized_error)  # ty: ignore[invalid-argument-type]
    app.add_exception_handler(UnidentifiedImageError, handle_unidentified_image)  # ty: ignore[invalid-argument-type]

    return app


def app() -> FastAPI:
    settings = Settings()

    # Logging is configured here since this application factory is called by Uvicorn.
    # Tests will call `create_app_from_settings()` directly, where logging may be mocked.
    setup_logging(verbosity=settings.log.verbosity)

    return create_app_from_settings(settings)


@asynccontextmanager
async def create_app_for_dependency_injection(
    settings: Settings | None = None,
    *,
    engine_args: Mapping[str, Any] | None = None,
) -> AsyncGenerator[FastAPI]:
    """Build an application and resolve its dependencies outside a request.

    CLI commands and the worker need the app's dependency graph without serving
    requests. Passing settings skips :func:`app`, which configures logging for
    Uvicorn and the worker; a command configures its own logging instead.

    :param settings:
        The settings to build the app from. Defaults to loading them through
        :func:`app`, which also configures logging.
    :param engine_args: Extra keyword arguments for the database engine factory.
    """
    application = app() if settings is None else create_app_from_settings(settings)

    if engine_args is not None:
        new_engine_factory = AsyncEngineFactory(engine_args=engine_args)
        application.dependency_overrides[engine_factory] = new_engine_factory

    async with LifespanManager(application):
        yield application


# https://github.com/fastapi/fastapi/discussions/8054#discussioncomment-11346542
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    await register_app(app)  # fastapi-injectable
    app.state.asynctasq = AsyncTasQIntegration()
    async with AsyncExitStack() as stack:
        app.state.stack = stack
        await stack.enter_async_context(app.state.asynctasq.lifespan(app))
        try:
            yield
        finally:
            del app.state.stack


async def store_response_object(request: Request, response: Response) -> None:
    # HACK:
    # FastAPI creates a temporary response object we can use to set headers,
    # however this response is overwritten if an exception is raised or a
    # Response object is returned. To restore our headers, we need to recover
    # this response object and transfer the headers over to the actual response.
    #
    # We'll use a global dependency to store FastAPI's temporary response in
    # the request, and then extract it further down at the ASGI middleware level.
    request.state.temp_response = response


def add_profiling_middleware(app: FastAPI) -> None:
    try:
        from pyinstrument import Profiler  # noqa: PLC0415
    except ModuleNotFoundError:
        log.warning(
            "Request profiling is unavailable due to pyinstrument not being installed. "
            "Disable in production with: BACKEND__LOG__PROFILING=0",
        )
        return

    log.warning(
        "Enabling request profiling with ?profile=1. "
        "Disable in production with: BACKEND__LOG__PROFILING=0",
    )

    # https://pyinstrument.readthedocs.io/en/latest/guide.html
    @app.middleware("http")
    async def profile_request(
        request: Request,
        call_next: Callable[[Request], Awaitable[object]],
    ) -> object:
        profiling = request.query_params.get("profile", False)
        if not profiling:
            return await call_next(request)

        profiler = Profiler()
        profiler.start()
        await call_next(request)
        profiler.stop()
        return HTMLResponse(profiler.output_html())


async def preserve_headers(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Merge headers from FastAPI's temporary response into the real response.

    Dependencies write headers to a response object that FastAPI discards when
    the route raises or returns its own response. This middleware restores those
    headers after exception handlers and inner middleware have run, but before
    the session and cookie middleware serialize the final response.
    """
    response = await call_next(request)

    temp_response = cast(Response | None, getattr(request.state, "temp_response", None))
    if temp_response is None:
        # Likely 404 Not Found, FastAPI routing returned before running dependencies
        return response

    if response is temp_response:
        return response

    for k, v in temp_response.headers.items():
        # HACK:
        # If a route returns plain data, FastAPI will automatically transfer
        # headers from the temporary response to the response object.
        # Ideally we'd detect that and skip transferring headers, but the
        # `response is temp_response` condition doesn't handle this.
        #
        # Skip values that were already transferred, but never overwrite distinct
        # values: multi-valued headers like Set-Cookie must be preserved as-is.
        if v not in response.headers.getlist(k):
            response.headers.append(k, v)

    return response


def handle_forced_response(request: Request, exc: ForcedResponse) -> Response:
    return exc.response


# https://fastapi.tiangolo.com/tutorial/handling-errors/#reuse-fastapis-exception-handlers
async def handle_entity_not_found(request: Request, exc: EntityNotFound) -> Response:
    http_exception = HTTPException(status_code=400, detail=str(exc))
    return await http_exception_handler(request, http_exception)


async def handle_orm_entity_not_found(request: Request, exc: ORMEntityNotFound) -> Response:
    # Heuristic to determine appropriate status code based on whether identifier
    # is present in path or not. Doesn't account for query parameters.
    idents = exc.ident if isinstance(exc.ident, tuple) else (exc.ident,)
    if idents:
        params = tuple(_coerce_path_param(v) for v in request.path_params.values())
        is_path_ident = all(any(ident == v for v in params) for ident in idents)
        status_code = 404 if is_path_ident else 400
    else:
        log.warning("ORMEntityNotFound missing ident values, assuming 400")
        status_code = 400

    http_exception = HTTPException(status_code=status_code, detail=str(exc))
    return await http_exception_handler(request, http_exception)


def _coerce_path_param(value: object) -> object:
    with suppress(ValueError):
        return UUID(str(value))
    return value


async def handle_file_processing_error(request: Request, exc: FileProcessingError) -> Response:
    http_exception = HTTPException(status_code=400, detail=str(exc))
    return await http_exception_handler(request, http_exception)


async def handle_image_animation_not_accepted(
    request: Request,
    exc: ImageAnimationNotAccepted,
) -> Response:
    http_exception = HTTPException(status_code=415, detail=str(exc))
    return await http_exception_handler(request, http_exception)


async def handle_image_format_not_accepted(
    request: Request,
    exc: ImageFormatNotAccepted,
) -> Response:
    http_exception = HTTPException(status_code=415, detail=str(exc))
    return await http_exception_handler(request, http_exception)


async def handle_unidentified_image(request: Request, exc: UnidentifiedImageError) -> Response:
    log.warning("Rejected unidentified image: %s", exc)
    http_exception = HTTPException(status_code=415, detail="Image format not accepted")
    return await http_exception_handler(request, http_exception)


async def handle_decompression_bomb(request: Request, exc: DecompressionBombError) -> Response:
    log.warning("Rejected decompression bomb: %s", exc)
    http_exception = HTTPException(status_code=400, detail="Image exceeds maximum pixel count")
    return await http_exception_handler(request, http_exception)


async def handle_unauthorized_error(request: Request, exc: UnauthorizedError) -> Response:
    http_exception = HTTPException(status_code=403, detail=str(exc))
    return await http_exception_handler(request, http_exception)
