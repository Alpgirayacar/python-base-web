"""Daily page-view and click totals (site_events_daily), without identifying anyone.

Page views: a pure ASGI middleware counts every successful HTML GET of the public site (not the
admin area, not static files or media, not bots) AFTER the response went out.

Clicks: /e accepts a click name from CLICK_NAMES only (static/js/beacon.js sends it for elements
with data-track="<name>"); anything else is ignored, so the table cannot be filled with junk.

Each count is written straight to AnalyticsService (one upsert). For a small site that is cheap
and loses nothing on a restart; the API template's minute-long InsightsBuffer would add a
background thread and a flush on shutdown for no gain here. If traffic grows, put a buffer behind
`count_page` / `count_click` without touching the routes.
"""

import logging
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form
from fastapi.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.service.registry import ServiceContainer, ServiceRegistry
from app.service.site import CLICK, PAGE
from app.service.visitors import DailyVisitorSet, VisitorClassifier
from app.web.deps import services, visitors

logger = logging.getLogger("app.tracking")

# The click names the site sends (data-track="..."). A new tracked element adds its name here.
CLICK_NAMES = frozenset(
    {"contact-email", "contact-phone", "share", "document-download", "audio-play", "social"}
)
NOT_COUNTED_PREFIXES = ("/admin/", "/static/", "/media/")
NOT_COUNTED_PATHS = frozenset({"/admin", "/e", "/healthz", "/robots.txt", "/sitemap.xml"})
MAX_NAME = 300

router = APIRouter()


def _header(scope: Scope, name: bytes) -> str:
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return bytes(value).decode("latin-1")
    return ""


class PageViewMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        container: ServiceContainer,
        classifier: VisitorClassifier,
        daily: DailyVisitorSet,
    ) -> None:
        self.app = app
        self.container = container
        self.classifier = classifier
        self.daily = daily

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = str(scope.get("path", ""))
        if (
            scope["type"] != "http"
            or scope.get("method") != "GET"
            or path in NOT_COUNTED_PATHS
            or path.startswith(NOT_COUNTED_PREFIXES)
        ):
            await self.app(scope, receive, send)
            return
        started: dict[str, object] = {}

        async def remember(message: Message) -> None:
            if message["type"] == "http.response.start":
                started["status"] = message["status"]
                for key, value in message.get("headers", []):
                    if key.lower() == b"content-type":
                        started["type"] = bytes(value).decode("latin-1")
            await send(message)

        await self.app(scope, receive, remember)
        if started.get("status") != 200 or not str(started.get("type", "")).startswith("text/html"):
            return
        user_agent = _header(scope, b"user-agent")
        if self.classifier.is_bot(user_agent):
            return
        client = scope.get("client")
        ip = str(client[0]) if client else ""
        referer, host = _header(scope, b"referer"), _header(scope, b"host")
        await run_in_threadpool(self._count, path, ip, user_agent, referer, host)

    def _count(self, path: str, ip: str, user_agent: str, referer: str, host: str) -> None:
        try:
            with self.container.scope() as registry:
                day = registry.analytics.today()
                visitor = self.classifier.visitor_hash(day, ip, user_agent)
                registry.analytics.count(
                    PAGE,
                    path[:MAX_NAME],
                    device=self.classifier.device(user_agent),
                    source=_source(referer, host),
                    visit=self.daily.first_today(day, visitor),
                )
        except Exception:
            # Statistics must never break a page: log and go on.
            logger.exception("page view could not be counted")


def _source(referer: str, own_host: str) -> str:
    """The referring host of a page view; "" for direct visits and links inside the site."""
    host = urlsplit(referer).hostname or ""
    own = own_host.split(":", 1)[0].lower()
    return "" if not host or host.lower() == own else host.lower()[:200]


@router.post("/e", status_code=204)
def click_beacon(
    request: Request,
    registry: Annotated[ServiceRegistry, Depends(services)],
    classifier: Annotated[VisitorClassifier, Depends(visitors)],
    n: Annotated[str, Form(max_length=MAX_NAME)] = "",
) -> Response:
    user_agent = request.headers.get("user-agent", "")
    if n in CLICK_NAMES and not classifier.is_bot(user_agent):
        registry.analytics.count(CLICK, n, device=classifier.device(user_agent))
    # Same answer either way: the beacon tells nothing about the allow-list.
    return Response(status_code=204)
