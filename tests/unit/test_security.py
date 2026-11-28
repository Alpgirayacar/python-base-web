"""Settings guards, CSRF, signed cookies, cookie flags, headers, the permission table, limits."""

import time
from types import SimpleNamespace
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.responses import Response

from app.admin.permissions import RULES
from app.core.config import ConfigurationError, load_settings
from app.core.cookies import SESSION_COOKIE, CookieJar
from app.core.csrf import CsrfProtector
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security_headers import SecurityHeaderPolicy
from app.core.signing import Signer
from app.integrations.identity import GoogleIdTokenVerifier, IdentityError
from app.main import create_app
from app.service.auth import pkce_challenge
from tests.conftest import UNREACHABLE_DATABASE_URL
from tests.support import CLIENT_ID, SECRET, MemoryStorage

# --- settings ------------------------------------------------------------------------------


@pytest.fixture
def offline_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DATABASE_URL)
    return monkeypatch


@pytest.mark.parametrize("name", ["SESSION_SECRET", "VIEW_SALT"])
def test_settings_refuse_short_secrets(offline_env: pytest.MonkeyPatch, name: str) -> None:
    offline_env.setenv(name, "short")
    with pytest.raises(ConfigurationError) as error:
        load_settings()
    assert "short" not in str(error.value)
    assert name in str(error.value) or "SETTINGS" in str(error.value)


@pytest.mark.parametrize(
    ("name", "value"), [("AUTH_DEV_LOGIN", "true"), ("SECURE_COOKIES", "false")]
)
def test_production_refuses_dev_login_and_insecure_cookies(
    offline_env: pytest.MonkeyPatch, name: str, value: str
) -> None:
    offline_env.setenv("ENVIRONMENT", "production")
    offline_env.setenv("AUTH_DEV_LOGIN", "false")
    offline_env.setenv(name, value)
    with pytest.raises(ConfigurationError):
        load_settings()


def test_production_settings_load_when_safe(offline_env: pytest.MonkeyPatch) -> None:
    offline_env.setenv("ENVIRONMENT", "production")
    offline_env.setenv("AUTH_DEV_LOGIN", "false")
    settings = load_settings()
    assert settings.secure_cookies and not settings.dev_login_enabled


def test_empty_settings_count_as_not_set(offline_env: pytest.MonkeyPatch) -> None:
    # Spec 0001 CB-3: `NAME=` in .env or `${NAME:-}` in compose arrives as an empty string.
    offline_env.setenv("TURNSTILE_SECRET_KEY", "")
    offline_env.setenv("TURNSTILE_SITE_KEY", "")
    offline_env.setenv("ARTICLE_PATH_PREFIX", "")
    settings = load_settings()
    assert settings.turnstile_secret_key is None
    assert settings.turnstile_site_key == ""
    assert settings.article_path_prefix == "/articles"


def test_an_empty_required_setting_is_still_missing(offline_env: pytest.MonkeyPatch) -> None:
    offline_env.setenv("SESSION_SECRET", "")
    with pytest.raises(ConfigurationError) as error:
        load_settings()
    assert "SESSION_SECRET" in str(error.value)


# --- CSRF ----------------------------------------------------------------------------------


def test_session_csrf_token_is_bound_to_its_session() -> None:
    csrf = CsrfProtector(SECRET)
    token = csrf.session_token("session-a")
    assert csrf.check_session("session-a", token)
    assert not csrf.check_session("session-b", token)
    assert not csrf.check_session("session-a", token[:-1] + ("0" if token[-1] != "0" else "1"))
    assert not csrf.check_session("session-a", None)
    assert not csrf.check_session(None, token)
    assert not CsrfProtector("x" * 48).check_session("session-a", token)


def test_signed_double_submit_needs_cookie_and_signature() -> None:
    csrf = CsrfProtector(SECRET)
    nonce = csrf.new_nonce()
    token = csrf.form_token(nonce)
    assert csrf.check_form(nonce, token)
    assert not csrf.check_form(csrf.new_nonce(), token)  # someone else's cookie
    assert not csrf.check_form(nonce, f"{nonce}.{'0' * 64}")  # forged signature
    assert not csrf.check_form(nonce, nonce)  # the bare cookie value
    assert not csrf.check_form(None, token)
    assert not CsrfProtector("x" * 48).check_form(nonce, token)


# --- signed values (the Google sign-in flow cookie) ---------------------------------------------


def test_signer_round_trip_tamper_and_expiry() -> None:
    now = [1_000_000.0]
    signer = Signer(SECRET, "google-sign-in", clock=lambda: now[0])
    value = signer.dumps({"state": "s1", "nonce": "n1"})
    assert signer.loads(value, 600) == {"state": "s1", "nonce": "n1"}
    body, stamp, signature = value.split(".")
    assert signer.loads(f"{body}x.{stamp}.{signature}", 600) is None
    assert signer.loads(f"{body}.{int(stamp) + 1}.{signature}", 600) is None
    assert Signer(SECRET, "another-purpose", clock=lambda: now[0]).loads(value, 600) is None
    now[0] += 601
    assert signer.loads(value, 600) is None


def test_pkce_challenge_is_rfc7636_s256() -> None:
    # RFC 7636, Appendix B.
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert pkce_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


# --- cookies -----------------------------------------------------------------------------------


def _set_cookie(jar: CookieJar) -> str:
    response = Response()
    jar.write(response, SESSION_COOKIE, "token-value", max_age_seconds=3600)
    return response.headers["set-cookie"]


def test_secure_session_cookie_has_host_prefix_and_flags() -> None:
    header = _set_cookie(CookieJar(secure=True))
    assert header.startswith("__Host-atakerarthouse_session=token-value")
    lowered = header.lower()
    for flag in ("httponly", "secure", "samesite=lax", "path=/", "max-age=3600"):
        assert flag in lowered
    assert "domain=" not in lowered


def test_local_session_cookie_drops_prefix_and_secure_only() -> None:
    header = _set_cookie(CookieJar(secure=False))
    lowered = header.lower()
    assert header.startswith("atakerarthouse_session=")
    assert "secure" not in lowered
    assert "httponly" in lowered and "samesite=lax" in lowered


# --- headers -------------------------------------------------------------------------------------


def test_csp_is_strict_and_allows_the_media_origin_only() -> None:
    policy = SecurityHeaderPolicy(media_origin="https://media.example.test")
    csp = policy.content_security_policy("/")
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp
    assert "script-src 'self'" in csp and "style-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
    assert "img-src 'self' data: https://media.example.test" in csp
    with_captcha = SecurityHeaderPolicy(turnstile=True)
    assert "challenges.cloudflare.com" in with_captcha.content_security_policy("/contact")
    assert "challenges.cloudflare.com" not in with_captcha.content_security_policy("/admin")


def test_public_page_carries_the_security_headers(offline_client: TestClient) -> None:
    response = offline_client.get("/healthz")
    assert response.status_code == 503  # the database is unreachable
    headers = response.headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in headers["permissions-policy"]
    assert "default-src 'self'" in headers["content-security-policy"]
    assert "x-request-id" in headers
    assert "x-robots-tag" not in headers
    assert "strict-transport-security" not in headers  # Nginx sets HSTS


def test_admin_pages_are_noindex_and_never_cached(offline_client: TestClient) -> None:
    response = offline_client.get("/admin/login")
    assert response.status_code == 200
    assert response.headers["x-robots-tag"].startswith("noindex")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"].startswith("text/html")


def test_admin_without_session_goes_to_login(offline_client: TestClient) -> None:
    response = offline_client.get("/admin/users", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"


def test_admin_sign_in_form_without_csrf_is_refused(offline_client: TestClient) -> None:
    response = offline_client.post("/admin/auth/dev-login", data={})
    assert response.status_code == 403
    assert response.headers["content-type"].startswith("text/html")


def test_errors_are_html_pages_without_details(offline_client: TestClient) -> None:
    response = offline_client.get("/articles")  # the database is down: 500
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("text/html")
    for leak in ("Traceback", "psycopg", "sqlalchemy", "OperationalError"):
        assert leak not in response.text
    assert response.headers["x-content-type-options"] == "nosniff"


def test_api_docs_are_not_served(offline_client: TestClient) -> None:
    for path in ("/docs", "/openapi.json", "/redoc"):
        assert offline_client.get(path).status_code in (404, 500)


# --- the permission table ---------------------------------------------------------------------


def _routes(offline_env: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """(method, path template) of every route, through FastAPI's included routers."""
    app = create_app(storage=MemoryStorage())
    return [
        (method, str(route.path))
        for route in iter_route_contexts(app.routes)
        for method in (route.methods or ())
    ]


def test_every_admin_route_is_in_the_permission_table(offline_env: pytest.MonkeyPatch) -> None:
    declared = {(m, path) for m, path in _routes(offline_env) if path.startswith("/admin")}
    assert declared, "no admin routes found"
    assert declared - RULES.keys() == set(), "add these routes to app/admin/permissions.py"
    assert RULES.keys() - declared == set(), "these rules name no route"


def test_public_and_admin_routes_are_apart(offline_env: pytest.MonkeyPatch) -> None:
    paths = {path for _, path in _routes(offline_env)}
    assert {"/contact", "/articles/{slug}", "/e", "/healthz", "/media/{key:path}"} <= paths
    admin_like = {p for p in paths if p.lower().startswith("/admin") and not p.startswith("/admin")}
    assert admin_like == set()


# --- rate limiting --------------------------------------------------------------------------------


def test_rate_limiter_counts_per_key_in_a_window() -> None:
    now = [0.0]
    limiter = SlidingWindowRateLimiter(2, 60, clock=lambda: now[0])
    assert limiter.hit("a") and limiter.hit("a")
    assert not limiter.hit("a")
    assert limiter.hit("b")
    now[0] = 61
    assert limiter.hit("a")


# --- the Google ID token ------------------------------------------------------------------


class _Keys:
    def __init__(self, key: Any) -> None:
        self.key = key

    def get_signing_key_from_jwt(self, token: str) -> Any:
        return SimpleNamespace(key=self.key)


def _id_token(private_key: Any, **changes: Any) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "123",
        "email": "Editor@Example.com",
        "email_verified": True,
        "nonce": "n-1",
        "iat": now,
        "exp": now + 300,
    }
    claims.update(changes)
    return jwt.encode(claims, private_key, algorithm="RS256")


def test_google_id_token_checks_signature_audience_nonce_and_email() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    verifier = GoogleIdTokenVerifier([CLIENT_ID], jwks_client=_Keys(key.public_key()))  # type: ignore[arg-type]
    identity = verifier.verify(_id_token(key), nonce="n-1")
    assert identity.email == "editor@example.com"
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cases = {
        "nonce_mismatch": (_id_token(key), "n-2"),
        "id_token_invalid": (_id_token(key, aud="someone-else"), "n-1"),
        "email_not_verified": (_id_token(key, email_verified=False), "n-1"),
        "id_token_expired": (_id_token(key, exp=int(time.time()) - 3600), "n-1"),
    }
    for code, (token, nonce) in cases.items():
        with pytest.raises(IdentityError) as error:
            verifier.verify(token, nonce=nonce)
        assert error.value.code == code
    with pytest.raises(IdentityError):
        verifier.verify(_id_token(other), nonce="n-1")
    with pytest.raises(IdentityError):
        verifier.verify(_id_token(key, iss="https://evil.example"), nonce="n-1")
