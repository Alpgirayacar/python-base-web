"""Spec 0002 (from bizesor spec 0025): the CSP lets Cloudflare Web Analytics' own beacon through
only when the setting is on, and only on the public pages; an empty token leaves Cloudflare off."""

import pytest

from app.container import build_cloudflare
from app.core.config import load_settings
from app.core.security_headers import (
    BEACON_REPORT_ORIGIN,
    BEACON_SCRIPT_ORIGIN,
    SecurityHeaderPolicy,
)
from tests.conftest import UNREACHABLE_DATABASE_URL


def _directive(csp: str, name: str) -> str:
    return next(part for part in csp.split("; ") if part.startswith(name + " "))


def test_when_off_the_csp_stays_closed_to_cloudflares_beacon() -> None:
    csp = SecurityHeaderPolicy().content_security_policy("/")
    assert BEACON_SCRIPT_ORIGIN not in csp and BEACON_REPORT_ORIGIN not in csp


def test_when_on_the_public_pages_let_in_the_beacon_and_its_reports() -> None:
    policy = SecurityHeaderPolicy(turnstile=True, web_analytics=True)
    csp = policy.content_security_policy("/contact")
    assert BEACON_SCRIPT_ORIGIN in _directive(csp, "script-src")
    assert BEACON_REPORT_ORIGIN in _directive(csp, "connect-src")
    assert "https://challenges.cloudflare.com" in _directive(csp, "script-src")
    admin = policy.content_security_policy("/admin/articles")
    assert BEACON_SCRIPT_ORIGIN not in admin and BEACON_REPORT_ORIGIN not in admin


@pytest.mark.parametrize(("value", "expected"), [("", False), ("false", False), ("true", True)])
def test_the_setting_is_off_unless_turned_on(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: bool
) -> None:
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DATABASE_URL)
    if value:
        monkeypatch.setenv("CLOUDFLARE_WEB_ANALYTICS_BEACON", value)
    else:
        monkeypatch.delenv("CLOUDFLARE_WEB_ANALYTICS_BEACON", raising=False)
    assert load_settings().cloudflare_web_analytics_beacon is expected


@pytest.mark.parametrize(("token", "built"), [("", False), ("  ", False), ("a-token", True)])
def test_an_empty_api_token_line_leaves_the_dashboard_box_off(
    monkeypatch: pytest.MonkeyPatch, token: str, built: bool
) -> None:
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DATABASE_URL)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", token)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("CLOUDFLARE_WEB_ANALYTICS_SITE_TAG", "fedcba9876543210fedcba9876543210")
    assert (build_cloudflare(load_settings()) is not None) is built
