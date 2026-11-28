"""Integration tests need a real PostgreSQL, and never the development one.

- scripts/check (and CI) start the throwaway database themselves and pass TEST_DATABASE_URL.
- Run any other way (the IDE's run button, plain `uv run pytest`), the session starts its own
  throwaway database (compose project atakerarthouse-ide) and removes it (down -v) when the
  session ends.
  DATABASE_URL is ignored, so a development setting can never reach these tests.

Isolation: every test leaves the tables empty (TRUNCATE after each test).
"""

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from app.main import create_app
from app.models import Base
from tests.dbsupport import ROOT_DIR, resolve_test_database, start_ide_database, stop_ide_database
from tests.support import FakeIdentity, FakeOAuth, MemoryStorage, override

BASE_URL = "https://testserver"
_CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    previous = os.environ.get("DATABASE_URL")
    url, start_own = resolve_test_database(os.environ)
    if start_own:
        start_ide_database()
    os.environ["DATABASE_URL"] = url
    try:
        command.upgrade(Config(str(ROOT_DIR / "alembic.ini")), "head")
        yield url
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        if start_own:
            stop_ide_database()


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    db_engine = create_engine(database_url, poolclass=NullPool)
    yield db_engine
    db_engine.dispose()


@pytest.fixture(autouse=True)
def _empty_tables(engine: Engine) -> Iterator[None]:
    yield
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


def csrf_from(html: str) -> str:
    found = _CSRF.search(html)
    assert found, "the page has no CSRF token"
    return found.group(1)


@dataclass
class Browser:
    """One visitor with its own cookie jar, talking to the shared app over https."""

    client: TestClient
    csrf: str = ""

    def get(self, path: str) -> Response:
        return self.client.get(path, follow_redirects=False)

    def page(self, path: str) -> str:
        """GET a page, remember its CSRF token, return the HTML."""
        response = self.client.get(path, follow_redirects=False)
        assert response.status_code == 200, (path, response.status_code)
        self.csrf = csrf_from(response.text)
        return response.text

    def post(
        self,
        path: str,
        data: dict[str, object] | None = None,
        files: list[tuple[str, tuple[str, bytes]]] | None = None,
        csrf: bool = True,
    ) -> Response:
        body: dict[str, object] = dict(data or {})
        if csrf:
            body.setdefault("csrf_token", self.csrf)
        return self.client.post(path, data=body, files=files, follow_redirects=False)


@dataclass
class Site:
    app: FastAPI
    storage: MemoryStorage
    oauth: FakeOAuth
    browsers: list[TestClient] = field(default_factory=list)

    def browser(self) -> Browser:
        client = TestClient(self.app, base_url=BASE_URL, raise_server_exceptions=False)
        self.browsers.append(client)
        return Browser(client)

    def superadmin(self) -> Browser:
        """Signed in with the local developer button (a super admin)."""
        browser = self.browser()
        browser.page("/admin/login")
        response = browser.post("/admin/auth/dev-login")
        assert response.status_code == 303, response.text
        assert response.headers["location"] == "/admin"
        browser.page("/admin")
        return browser

    def google_sign_in(self, browser: Browser, email: str) -> Response:
        """The whole code flow; returns the callback's response."""
        start = browser.client.get("/admin/auth/google/start", follow_redirects=False)
        assert start.status_code == 303, start.text
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        return browser.client.get(
            "/admin/auth/google/callback",
            params={"code": email, "state": state},
            follow_redirects=False,
        )

    def signed_in(self, role: str, email: str | None = None) -> Browser:
        """A user with `role`, added by a super admin, then signed in with Google."""
        email = email or f"{role}@example.com"
        admin = self.superadmin()
        admin.page("/admin/users")
        created = admin.post("/admin/users", {"email": email, "role": role})
        assert created.headers["location"].endswith("notice=saved"), created.headers["location"]
        browser = self.browser()
        response = self.google_sign_in(browser, email)
        assert response.status_code == 303 and response.headers["location"] == "/admin"
        browser.page("/admin")
        return browser


@pytest.fixture
def site(database_url: str) -> Iterator[Site]:
    storage = MemoryStorage()
    app = create_app(storage=storage)
    oauth = FakeOAuth()
    override(app, identity=FakeIdentity(), oauth=oauth)
    built = Site(app, storage, oauth)
    try:
        yield built
    finally:
        for client in built.browsers:
            client.close()
        app.state.container.close()
