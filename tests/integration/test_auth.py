"""Schema, Google sign-in, sessions, roles, CSRF of the admin area (real PostgreSQL)."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text

from tests.dbsupport import ROOT_DIR
from tests.integration.conftest import Site

pytestmark = pytest.mark.integration


def _sessions(engine: Engine, email: str) -> list[tuple[int, object]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT s.id, s.revoked_at FROM auth_sessions s"
                " JOIN admin_users u ON u.id = s.user_id WHERE u.email = :email ORDER BY s.id"
            ),
            {"email": email},
        )
        return [(int(row[0]), row[1]) for row in rows]


def test_migrations_reach_head_without_drift(database_url: str, engine: Engine) -> None:
    command.check(Config(str(ROOT_DIR / "alembic.ini")))
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        tables = {
            row[0]
            for row in connection.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        }
    assert version == "0005"
    assert "refresh_tokens" not in tables and "auth_sessions" in tables
    assert "cloudflare_daily_stats" in tables  # spec 0002
    assert "products" in tables  # spec 0003
    assert "artists" in tables  # spec 0004


def test_listed_google_address_signs_in_and_gets_a_session(site: Site, engine: Engine) -> None:
    editor = site.signed_in("editor")
    assert 'action="/admin/logout"' in editor.page("/admin")
    cookie_names = {cookie.name for cookie in editor.client.cookies.jar}
    assert "__Host-atakerarthouse_session" in cookie_names
    sessions = _sessions(engine, "editor@example.com")
    assert len(sessions) == 1 and sessions[0][1] is None
    with engine.connect() as connection:
        stored = connection.execute(text("SELECT token_hash FROM auth_sessions")).scalars().all()
    token = editor.client.cookies.get("__Host-atakerarthouse_session")
    assert token and token not in stored  # only the hash is stored


def test_unlisted_google_address_is_refused(site: Site, engine: Engine) -> None:
    browser = site.browser()
    response = site.google_sign_in(browser, "stranger@example.com")
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login?error=user_not_allowed"
    assert browser.get("/admin").headers["location"] == "/admin/login"
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM auth_sessions")).scalar() == 0


def test_callback_with_a_wrong_state_is_refused(site: Site) -> None:
    site.superadmin().page("/admin/users")
    browser = site.browser()
    start = browser.get("/admin/auth/google/start")
    assert start.status_code == 303
    response = browser.client.get(
        "/admin/auth/google/callback",
        params={"code": "dev@localhost", "state": "forged"},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/admin/login?error=state_mismatch"


def test_callback_without_the_flow_cookie_is_refused(site: Site) -> None:
    browser = site.browser()
    response = browser.client.get(
        "/admin/auth/google/callback", params={"code": "x", "state": "y"}, follow_redirects=False
    )
    assert response.headers["location"] == "/admin/login?error=signin_expired"


def test_editor_cannot_open_superadmin_or_admin_pages(site: Site) -> None:
    editor = site.signed_in("editor")
    assert editor.get("/admin/users").status_code == 403
    assert editor.get("/admin/audit").status_code == 403
    assert editor.get("/admin/messages").status_code == 403
    assert editor.get("/admin/articles").status_code == 200
    admin = site.signed_in("admin")
    assert admin.get("/admin/messages").status_code == 200
    assert admin.get("/admin/users").status_code == 403


def test_logout_revokes_the_session_row(site: Site, engine: Engine) -> None:
    editor = site.signed_in("editor")
    old_token = editor.client.cookies.get("__Host-atakerarthouse_session")
    response = editor.post("/admin/logout")
    assert response.status_code == 303 and response.headers["location"] == "/admin/login"
    sessions = _sessions(engine, "editor@example.com")
    assert len(sessions) == 1 and sessions[0][1] is not None
    # The old cookie value no longer opens anything.
    replay = site.browser()
    replay.client.cookies.set("__Host-atakerarthouse_session", str(old_token))
    assert replay.get("/admin").headers["location"] == "/admin/login"


def test_role_change_revokes_the_users_sessions(site: Site, engine: Engine) -> None:
    editor = site.signed_in("editor")
    admin = site.superadmin()
    admin.page("/admin/users")
    with engine.connect() as connection:
        user_id = connection.execute(
            text("SELECT id FROM admin_users WHERE email = 'editor@example.com'")
        ).scalar_one()
    changed = admin.post(f"/admin/users/{user_id}", {"role": "admin", "is_active": "1"})
    assert changed.headers["location"].endswith("notice=saved")
    assert all(revoked is not None for _, revoked in _sessions(engine, "editor@example.com"))
    assert editor.get("/admin").headers["location"] == "/admin/login"


def test_sign_in_rotates_the_session(site: Site, engine: Engine) -> None:
    browser = site.browser()
    browser.page("/admin/login")
    login_token = browser.csrf
    assert browser.post("/admin/auth/dev-login").status_code == 303
    first = browser.client.cookies.get("__Host-atakerarthouse_session")
    response = browser.post("/admin/auth/dev-login", {"csrf_token": login_token})
    assert response.status_code == 303
    second = browser.client.cookies.get("__Host-atakerarthouse_session")
    assert first != second
    sessions = _sessions(engine, "dev@localhost")
    assert len(sessions) == 2 and sessions[0][1] is not None and sessions[1][1] is None


def test_admin_post_without_or_with_a_foreign_csrf_token_is_refused(site: Site) -> None:
    admin = site.superadmin()
    assert admin.post("/admin/tags", {"name": "Faith"}, csrf=False).status_code == 403
    other = site.superadmin()
    stolen = other.csrf
    assert admin.post("/admin/tags", {"name": "Faith", "csrf_token": stolen}).status_code == 403
    assert admin.post("/admin/tags", {"name": "Faith"}).status_code == 303


def test_admin_writes_are_audited(site: Site, engine: Engine) -> None:
    admin = site.superadmin()
    admin.post("/admin/tags", {"name": "Faith"})
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT email, method, path, status FROM audit_log")).all()
    assert ("dev@localhost", "POST", "/admin/tags", 303) in [tuple(row) for row in rows]
