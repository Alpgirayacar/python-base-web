"""Daily click totals (site_events_daily), without identifying anyone.

Spec 0002: page views and visits come from Cloudflare Web Analytics; `PageViewMiddleware` below
is not added in app/main.py (kept, with its tests, to turn it back on if ever wanted).

Clicks (spec 0002 CB-6): /e accepts a click name from CLICK_NAMES only (static/js/beacon.js sends
it for elements with data-track="<name>"), and a click counts only when every check of
`ClickFilter` passes: the name is on the allow-list, the request comes from a page of this site,
it is not a bot, not a signed-in admin, not a private address, and the same browser did not send
the same name within 2 seconds. Anything else is ignored, so the table cannot be filled with junk.

Page views (off): a pure ASGI middleware counts every successful HTML GET of the public site (not
the admin area, not static files or media, not bots) AFTER the response went out.

Each count is written straight to AnalyticsService (one upsert). For a small site that is cheap
and loses nothing on a restart; the API template's minute-long InsightsBuffer would add a
background thread and a flush on shutdown for no gain here. If traffic grows, put a buffer behind
`count_page` / `count_click` without touching the routes.
"""

import hashlib
import ipaddress
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form
from fastapi.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.addresses import ClientAddress
from app.core.cookies import SESSION_COOKIE
from app.core.http import HttpToolkit
from app.service.registry import ServiceContainer, ServiceRegistry
from app.service.site import CLICK, PAGE
from app.service.visitors import DailyVisitorSet, VisitorClassifier
from app.web.deps import services, visitors

logger = logging.getLogger("app.tracking")

# The click names the site sends (data-track="..."). A new tracked element adds its name here.
CLICK_NAMES = frozenset(
    {
        "contact-email",
        "contact-phone",
        "share",
        "document-download",
        "audio-play",
        "social",
        "product-contact",  # spec 0003: "Contact us about this product"
    }
)
NOT_COUNTED_PREFIXES = ("/admin/", "/static/", "/media/")
NOT_COUNTED_PATHS = frozenset({"/admin", "/e", "/healthz", "/robots.txt", "/sitemap.xml"})
MAX_NAME = 300

CLICK_REPEAT_SECONDS = 2.0
CLICK_FILTER_MAX_KEYS = 10_000

router = APIRouter()


class ClickFilter:
    """Spec 0002 CB-6 (from bizesor spec 0026, which took it from ST's ClickCountFilter): which
    clicks count. Memory only; the repeat check keeps a hash of address group + user agent + name,
    never the address itself."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._lock = threading.Lock()
        self._seen: OrderedDict[str, float] = OrderedDict()

    @staticmethod
    def same_origin(request: Request) -> bool:
        """Sent by a page of this site: Sec-Fetch-Site says so, or (older browsers) Origin is
        this host. A request with neither is not counted."""
        fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
        if fetch_site:
            return fetch_site == "same-origin"
        origin = urlsplit(request.headers.get("origin", "").strip())
        host = request.headers.get("host", "").split(":", 1)[0].lower()
        return origin.scheme in ("http", "https") and bool(host) and origin.hostname == host

    @staticmethod
    def private(ip: str) -> bool:
        """Loopback, private networks (Docker) and link-local addresses never count."""
        try:
            parsed = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return parsed.is_private or parsed.is_loopback or parsed.is_link_local

    @staticmethod
    def signed_in(request: Request) -> bool:
        kit: HttpToolkit = request.app.state.toolkit
        return bool(kit.cookies.read(request, SESSION_COOKIE))

    def repeat(self, client: str, name: str) -> bool:
        """True when the same client sent the same name within CLICK_REPEAT_SECONDS; the first
        one is remembered (a repeat does not stretch the window)."""
        key = hashlib.sha256(f"{client}|{name}".encode()).hexdigest()
        now = self._now()
        with self._lock:
            seen = self._seen.get(key)
            if seen is not None and now - seen < CLICK_REPEAT_SECONDS:
                return True
            self._seen[key] = now
            self._seen.move_to_end(key)
            while self._seen:
                oldest_key, oldest = next(iter(self._seen.items()))
                if now - oldest < CLICK_REPEAT_SECONDS and len(self._seen) <= CLICK_FILTER_MAX_KEYS:
                    break
                del self._seen[oldest_key]
            return False

    def counts(self, request: Request, name: str, classifier: VisitorClassifier) -> bool:
        user_agent = request.headers.get("user-agent", "")
        address = ClientAddress.of(request)
        if (
            name not in CLICK_NAMES
            or classifier.is_bot(user_agent)
            or not self.same_origin(request)
            or self.private(address.ip)
            or self.signed_in(request)
        ):
            return False
        return not self.repeat(f"{address.group}|{user_agent}", name)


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
    click_filter: ClickFilter = request.app.state.click_filter
    if click_filter.counts(request, n, classifier):
        registry.analytics.count(CLICK, n, device=classifier.device(user_agent))
    # Same answer either way: the beacon tells nothing about the allow-list.
    return Response(status_code=204)
