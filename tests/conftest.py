"""Shared fixtures. Every test starts from the same, complete test environment."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.support import BASE_ENV, MemoryStorage

# Port 1 refuses connections immediately: a database that is down, without waiting for a timeout.
UNREACHABLE_DATABASE_URL = "postgresql+psycopg://probe:probe-password-123@127.0.0.1:1/nowhere"
OPTIONAL_SETTINGS = (
    "INITIAL_SUPERADMINS",
    "TURNSTILE_SECRET_KEY",
    "TURNSTILE_SITE_KEY",
    "LOG_LEVEL",
    "STORAGE_BACKEND",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_WEB_ANALYTICS_SITE_TAG",
    "CLOUDFLARE_WEB_ANALYTICS_BEACON",
)


@pytest.fixture(autouse=True)
def test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in BASE_ENV.items():
        monkeypatch.setenv(name, value)
    for name in OPTIONAL_SETTINGS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def offline_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """App wired to an unreachable database; unit tests never need a real one."""
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DATABASE_URL)
    app = create_app(storage=MemoryStorage())
    with TestClient(
        app, base_url="https://testserver", raise_server_exceptions=False
    ) as test_client:
        yield test_client
