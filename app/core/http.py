"""The process-wide HTTP helpers both areas (app.web, app.admin) use, built once by app.main.

They live here, at the bottom of the layers, because the two areas must not import each other.
"""

from dataclasses import dataclass

from starlette.requests import Request

from app.core.cookies import CookieJar
from app.core.csrf import CsrfProtector
from app.core.rate_limit import RateLimiter
from app.core.signing import Signer
from app.core.templating import PageRenderer

FLOW_MAX_AGE_SECONDS = 600  # a Google sign-in must finish within 10 minutes


@dataclass(frozen=True)
class HttpToolkit:
    renderer: PageRenderer
    csrf: CsrfProtector
    cookies: CookieJar
    # Signs the Google sign-in flow cookie (state, nonce, PKCE verifier).
    flow_signer: Signer
    # Sign-in endpoints (AUTH_RATE_LIMIT_PER_MINUTE) and public forms, per client address.
    login_limiter: RateLimiter
    form_limiter: RateLimiter


def toolkit(request: Request) -> HttpToolkit:
    kit: HttpToolkit = request.app.state.toolkit
    return kit


async def submitted_field(request: Request, name: str) -> str:
    """A text field of a submitted form ("" when missing or not text)."""
    form = await request.form()
    value = form.get(name)
    return value if isinstance(value, str) else ""
