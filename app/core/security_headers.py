"""Baseline security headers on every response of the site and the admin area (docs/security.md).

The pages carry no inline script or style, so the CSP allows scripts and styles from this origin
only. Images and audio may also come from the file store's origin (STORAGE_PUBLIC_BASE_URL); the
Turnstile widget's origin is added only when a site key is configured, and Cloudflare Web
Analytics' beacon (script and report origins, the script Cloudflare itself puts into the pages)
only when CLOUDFLARE_WEB_ANALYTICS_BEACON is on (spec 0002), on the public pages only. HSTS is
set by the TLS-terminating Nginx, not here: this app also serves plain HTTP locally.

The admin area additionally gets `X-Robots-Tag: noindex` and `Cache-Control: no-store`: its pages
show drafts and personal data and must never sit in a shared or browser cache.
"""

from dataclasses import dataclass
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

ADMIN_PREFIX = "/admin"
TURNSTILE_ORIGIN = "https://challenges.cloudflare.com"
# Spec 0002: Cloudflare Web Analytics' beacon script, and where it reports page loads.
BEACON_SCRIPT_ORIGIN = "https://static.cloudflareinsights.com"
BEACON_REPORT_ORIGIN = "https://cloudflareinsights.com"
NONE = "'none'"

BASE_HEADERS: tuple[tuple[str, str], ...] = (
    ("x-content-type-options", "nosniff"),
    ("x-frame-options", "DENY"),
    ("referrer-policy", "strict-origin-when-cross-origin"),
    ("cross-origin-opener-policy", "same-origin"),
    ("permissions-policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
)
ADMIN_HEADERS: tuple[tuple[str, str], ...] = (
    ("x-robots-tag", "noindex, nofollow"),
    ("cache-control", "no-store"),
)


def origin_of(url: str) -> str | None:
    """scheme://host[:port] of an absolute URL; None for a relative one (same origin)."""
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}"


@dataclass(frozen=True)
class SecurityHeaderPolicy:
    media_origin: str | None = None
    turnstile: bool = False
    web_analytics: bool = False

    def content_security_policy(self, path: str) -> str:
        media = f" {self.media_origin}" if self.media_origin else ""
        public = not self.is_admin(path)
        captcha = f" {TURNSTILE_ORIGIN}" if self.turnstile and public else ""
        beacon = self.web_analytics and public
        scripts = captcha + (f" {BEACON_SCRIPT_ORIGIN}" if beacon else "")
        reports = captcha + (f" {BEACON_REPORT_ORIGIN}" if beacon else "")
        directives = [
            "default-src 'self'",
            f"script-src 'self'{scripts}",
            "style-src 'self'",
            f"img-src 'self' data:{media}",
            f"media-src 'self'{media}",
            "font-src 'self'",
            f"connect-src 'self'{reports}",
            f"frame-src {captcha.strip() or NONE}",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
        return "; ".join(directives)

    @staticmethod
    def is_admin(path: str) -> bool:
        return path == ADMIN_PREFIX or path.startswith(ADMIN_PREFIX + "/")

    def headers_for(self, path: str) -> list[tuple[str, str]]:
        headers = [*BASE_HEADERS, ("content-security-policy", self.content_security_policy(path))]
        if self.is_admin(path):
            headers.extend(ADMIN_HEADERS)
        return headers


class SecurityHeadersMiddleware:
    """Adds the headers unless the response already set them (a stricter CSP on /media, say).

    Responses built outside this middleware (unhandled errors) use `policy.headers_for` directly.
    """

    def __init__(self, app: ASGIApp, policy: SecurityHeaderPolicy) -> None:
        self.app = app
        self.policy = policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        wanted = self.policy.headers_for(scope["path"])

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                for name, value in wanted:
                    if name.encode() not in present:
                        headers.append((name.encode(), value.encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
