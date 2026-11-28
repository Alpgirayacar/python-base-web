"""How every cookie of the application is written (docs/security.md, Sessions).

Always HttpOnly, SameSite=Lax and Path=/. With SECURE_COOKIES on (required in production) a
cookie is also Secure and its name carries the `__Host-` prefix: browsers then refuse it unless
it came over HTTPS from this exact host with Path=/ and no Domain, so a sibling subdomain can
neither set nor overwrite it. Locally over plain http the prefix and Secure are left out.
"""

from dataclasses import dataclass

from starlette.requests import Request
from starlette.responses import Response

HOST_PREFIX = "__Host-"


@dataclass(frozen=True)
class CookieJar:
    secure: bool
    app_slug: str = "atakerarthouse"

    def name(self, purpose: str) -> str:
        base = f"{self.app_slug}_{purpose}"
        return f"{HOST_PREFIX}{base}" if self.secure else base

    def read(self, request: Request, purpose: str) -> str | None:
        return request.cookies.get(self.name(purpose))

    def write(
        self, response: Response, purpose: str, value: str, max_age_seconds: int | None = None
    ) -> None:
        response.set_cookie(
            self.name(purpose),
            value,
            max_age=max_age_seconds,
            path="/",
            secure=self.secure,
            httponly=True,
            samesite="lax",
        )

    def clear(self, response: Response, purpose: str) -> None:
        response.delete_cookie(
            self.name(purpose), path="/", secure=self.secure, httponly=True, samesite="lax"
        )


# The cookies the application writes.
SESSION_COOKIE = "session"  # admin session: a random token, its sha256 is in auth_sessions
FLOW_COOKIE = "signin"  # Google sign-in in progress: signed state + nonce + PKCE verifier
FORM_COOKIE = "csrf"  # nonce of the signed double-submit CSRF token (public forms, sign-in)
