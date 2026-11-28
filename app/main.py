"""Application factory: the public site and the /admin area in one FastAPI app.

Run with:  uvicorn app.main:create_app --factory
"""

import asyncio
import contextlib
import logging
import threading
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from app.admin.audit import AuditMiddleware
from app.admin.router import build_admin_router
from app.container import build_container
from app.core.clock import LOCAL_ZONE
from app.core.config import Settings, load_settings
from app.core.cookies import CookieJar
from app.core.csrf import CsrfProtector
from app.core.errors import AppError, AuthenticationError, NotFoundError, code_for_status
from app.core.http import HttpToolkit
from app.core.logging import (
    REQUEST_ID_HEADER,
    RequestIdMiddleware,
    configure_logging,
    current_request_id,
)
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security_headers import (
    SecurityHeaderPolicy,
    SecurityHeadersMiddleware,
    origin_of,
)
from app.core.signing import Signer
from app.core.templating import STATIC_DIR, PageRenderer
from app.integrations.storage import FileStorage
from app.service.catalog import PRODUCT_PATH_PREFIX
from app.service.registry import ServiceContainer
from app.service.visitors import DailyVisitorSet, VisitorClassifier
from app.web.router import build_public_router
from app.web.tracking import ClickFilter

logger = logging.getLogger("app.errors")
LOGIN_PATH = "/admin/login"


def _is_admin(path: str) -> bool:
    return path == "/admin" or path.startswith("/admin/")


class ErrorPages:
    """Every error is an HTML page (no stack trace, no SQL, no path); a 404 of the public site
    first looks for a stored redirect (an old address of moved content)."""

    def __init__(self, container: ServiceContainer, policy: SecurityHeaderPolicy) -> None:
        self.container = container
        self.policy = policy

    def page(self, request: Request, status: int, code: str) -> Response:
        kit: HttpToolkit = request.app.state.toolkit
        template = "admin/error.html" if _is_admin(request.url.path) else "web/error.html"
        return kit.renderer.render(
            request,
            template,
            {"status": status, "code": code, "request_id": current_request_id()},
            status_code=status,
        )

    async def redirect_for(self, request: Request) -> Response | None:
        if request.method not in ("GET", "HEAD") or _is_admin(request.url.path):
            return None
        found = await run_in_threadpool(self._lookup, request.url.path)
        if found is None:
            return None
        target, status = found
        if request.url.query:
            target = f"{target}?{request.url.query}"
        return RedirectResponse(target, status_code=status)

    def _lookup(self, path: str) -> tuple[str, int] | None:
        try:
            with self.container.scope() as services:
                row = services.redirects.resolve(path[:500])
                # A site path (database CHECK): never another host, so never an open redirect.
                return row.target_path, row.status_code
        except NotFoundError:
            return None
        except SQLAlchemyError:
            logger.exception("redirect lookup failed")
            return None

    async def app_error(self, request: Request, exc: Exception) -> Response:
        if not isinstance(exc, AppError):  # registered only for this type
            raise exc
        if isinstance(exc, AuthenticationError) and _is_admin(request.url.path):
            return RedirectResponse(LOGIN_PATH, status_code=303)
        if exc.status == 404:
            redirect = await self.redirect_for(request)
            if redirect is not None:
                return redirect
        return self.page(request, exc.status, exc.code)

    async def http_error(self, request: Request, exc: Exception) -> Response:
        if not isinstance(exc, StarletteHTTPException):
            raise exc
        if exc.status_code == 404:
            redirect = await self.redirect_for(request)
            if redirect is not None:
                return redirect
        return self.page(request, exc.status_code, code_for_status(exc.status_code))

    async def validation_error(self, request: Request, exc: Exception) -> Response:
        if not isinstance(exc, RequestValidationError):
            raise exc
        # Never echo the submitted values back.
        return self.page(request, 422, "validation_error")

    async def unhandled(self, request: Request, exc: Exception) -> Response:
        request_id = current_request_id()
        logger.error("unhandled error", exc_info=exc, extra={"request_id": request_id})
        try:
            response = self.page(request, 500, "internal_error")
        except Exception:
            response = Response("500", status_code=500, media_type="text/plain")
        # Built outside every middleware (ServerErrorMiddleware is outermost): set the headers.
        if request_id:
            response.headers[REQUEST_ID_HEADER] = request_id
        for name, value in self.policy.headers_for(request.url.path):
            response.headers.setdefault(name, value)
        return response


CLOUDFLARE_FIRST_DELAY_SECONDS = 120
CLOUDFLARE_EVERY_SECONDS = 6 * 60 * 60


async def _keep_cloudflare_history(container: ServiceContainer, stopping: threading.Event) -> None:
    """Spec 0002 CB-3: Cloudflare's daily numbers into the database, 2 minutes after start and
    then every 6 hours. The first run fills the ~6 months Cloudflare still has."""

    def once() -> None:
        with container.scope() as registry:
            run = registry.cloudflare_history.run_once(stopping.wait)
        if run.skipped:
            return
        logger.info(
            "cloudflare history: %d planned, %d saved, %d failed%s",
            run.planned,
            run.saved,
            run.failed,
            f", stopped: {run.stopped}" if run.stopped else "",
        )

    await asyncio.sleep(CLOUDFLARE_FIRST_DELAY_SECONDS)
    while not stopping.is_set():
        try:
            await run_in_threadpool(once)
        except Exception:  # one bad run must not stop the next ones
            logger.exception("cloudflare history run failed")
        await asyncio.sleep(CLOUDFLARE_EVERY_SECONDS)


def _lifespan(container: ServiceContainer) -> Callable[[FastAPI], Any]:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        emails = container.settings.initial_superadmin_list
        if emails:
            try:
                with container.scope() as services:
                    added = await run_in_threadpool(services.auth.bootstrap_superadmins, emails)
                if added:
                    logger.info("initial super admins added", extra={"count": len(added)})
            except SQLAlchemyError:
                logger.exception("could not add the initial super admins")
        tasks = []
        stopping = threading.Event()
        if container.deps.cloudflare is not None and container.settings.environment != "test":
            tasks.append(asyncio.create_task(_keep_cloudflare_history(container, stopping)))
        try:
            yield
        finally:
            stopping.set()  # a history run between two days ends at once
            for task in tasks:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            container.close()

    return lifespan


def _local_time(moment: datetime) -> datetime:
    return moment.astimezone(LOCAL_ZONE)


def _toolkit(settings: Settings) -> HttpToolkit:
    secret = settings.session_secret.get_secret_value()
    renderer = PageRenderer(
        {
            "app_name": settings.app_name,
            "article_prefix": settings.article_path_prefix.rstrip("/"),
            "product_prefix": PRODUCT_PATH_PREFIX,
            "turnstile_site_key": settings.turnstile_site_key,
            "public_base_url": settings.public_base_url.rstrip("/"),
            "local": _local_time,
        }
    )
    return HttpToolkit(
        renderer=renderer,
        csrf=CsrfProtector(secret),
        cookies=CookieJar(secure=settings.secure_cookies),
        flow_signer=Signer(secret, "google-sign-in"),
        login_limiter=SlidingWindowRateLimiter(settings.auth_rate_limit_per_minute),
        form_limiter=SlidingWindowRateLimiter(settings.contact_rate_limit_per_minute),
    )


def create_app(settings: Settings | None = None, *, storage: FileStorage | None = None) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(settings.log_level)
    container = build_container(settings, storage=storage)
    policy = SecurityHeaderPolicy(
        media_origin=origin_of(settings.storage_public_base_url),
        turnstile=bool(settings.turnstile_site_key),
        web_analytics=settings.cloudflare_web_analytics_beacon,
    )
    errors = ErrorPages(container, policy)
    classifier = VisitorClassifier(settings.view_salt.get_secret_value())
    daily = DailyVisitorSet()

    app = FastAPI(
        title=settings.app_name,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan(container),
    )
    app.state.container = container
    app.state.toolkit = _toolkit(settings)
    app.state.visitors = classifier
    app.state.daily_visitors = daily
    app.state.click_filter = ClickFilter()  # spec 0002 CB-6

    app.add_middleware(AuditMiddleware, container=container)  # innermost
    # Spec 0002 CB-1: the site does not count page views and visits itself; they come from
    # Cloudflare Web Analytics (app/service/cloudflare.py). PageViewMiddleware and its tests stay;
    # to count again, import it from app.web.tracking and add it back here:
    #   app.add_middleware(PageViewMiddleware, container=container, classifier=classifier,
    #                      daily=daily)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, policy=policy)
    app.add_exception_handler(AppError, errors.app_error)
    app.add_exception_handler(StarletteHTTPException, errors.http_error)
    app.add_exception_handler(RequestValidationError, errors.validation_error)
    app.add_exception_handler(Exception, errors.unhandled)
    if settings.dev_login_enabled:
        logger.warning("AUTH_DEV_LOGIN is on: anyone reaching /admin/login can sign in")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(build_admin_router())
    # Development only: in production Nginx serves /media/ from the files folder.
    serve_media = settings.storage_backend == "local" and not settings.is_production
    app.include_router(build_public_router(settings.article_path_prefix, serve_media=serve_media))
    return app
