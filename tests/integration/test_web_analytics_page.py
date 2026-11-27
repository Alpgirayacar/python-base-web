"""Spec 0002 (from bizesor spec 0025) against a real PostgreSQL: with the setting on, the public
pages' CSP lets in Cloudflare's own beacon (Cloudflare adds the tag at its edge, so the page
carries no tag of ours: two beacons would count every visit twice); the admin area never does."""

import pytest
from fastapi.testclient import TestClient

from app.core.security_headers import BEACON_REPORT_ORIGIN, BEACON_SCRIPT_ORIGIN
from app.main import create_app
from tests.support import MemoryStorage

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("beacon", ["false", "true"])
def test_the_csp_opens_for_the_beacon_on_public_pages_only_when_on(
    database_url: str, monkeypatch: pytest.MonkeyPatch, beacon: str
) -> None:
    monkeypatch.setenv("CLOUDFLARE_WEB_ANALYTICS_BEACON", beacon)
    app = create_app(storage=MemoryStorage())
    try:
        with TestClient(app) as client:
            home = client.get("/")
            login = client.get("/admin/login")
    finally:
        app.state.container.close()
    assert home.status_code == 200
    csp = home.headers["content-security-policy"]
    on = beacon == "true"
    assert (BEACON_SCRIPT_ORIGIN in csp) is on and (BEACON_REPORT_ORIGIN in csp) is on
    assert "cloudflareinsights" not in home.text  # Cloudflare adds the tag, we never do
    assert BEACON_SCRIPT_ORIGIN not in login.headers["content-security-policy"]
