"""Spec 0002 (from bizesor spec 0026) against a real PostgreSQL: Cloudflare's daily numbers kept for
good, the history page and the dashboard whose visits come from Cloudflare."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import Engine, text

from app.core.clock import Clock
from app.integrations.cloudflare import (
    CachedCloudflare,
    CloudflareSummary,
    CloudflareUnavailableError,
    CountedName,
)
from app.repositories.site import CloudflareRow
from app.service.registry import ServiceContainer
from tests.integration.conftest import Site

pytestmark = pytest.mark.integration

SOURCE_NOTE = "Kaynak: Cloudflare Web Analytics"
FETCHED = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)
I_DOTLESS = chr(0x131)


class _Cloudflare:
    def __init__(self, error: str = "") -> None:
        self.error = error

    def summary(self, start: datetime, end: datetime, top: int = 10) -> CloudflareSummary:
        if self.error:
            raise CloudflareUnavailableError(self.error)
        lists = {
            "pages": [CountedName("/live-page", 7, 3)],
            "devices": [CountedName("mobile", 7, 3)],
        }
        return CloudflareSummary(page_views=4321, visits=1234, lists=lists)


def _container(site: Site) -> ServiceContainer:
    found: ServiceContainer = site.app.state.container
    return found


def _use(site: Site, cloudflare: _Cloudflare | None) -> None:
    container = _container(site)
    cached = CachedCloudflare(cloudflare) if cloudflare else None  # type: ignore[arg-type]
    container.deps = replace(container.deps, cloudflare=cached)


def _keep(site: Site, day: date, rows: list[CloudflareRow]) -> None:
    with _container(site).scope() as registry:
        registry.uow.cloudflare_stats.replace_day(day, rows, FETCHED)
        registry.uow.commit()


def test_a_day_kept_again_replaces_the_rows_before_it(site: Site, engine: Engine) -> None:
    day = date(2026, 11, 20)
    _keep(site, day, [CloudflareRow("total", "*", 10, 4), CloudflareRow("pages", "/a", 10, 4)])
    _keep(site, day, [CloudflareRow("total", "*", 12, 5)])
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT kind, key, page_views, visits FROM cloudflare_daily_stats")
        ).all()
    assert [tuple(row) for row in rows] == [("total", "*", 12, 5)]


def test_a_run_keeps_the_days_cloudflare_gives(site: Site, engine: Engine) -> None:
    _use(site, _Cloudflare())
    pauses: list[float] = []

    def wait(seconds: float) -> bool:  # "stopping" after the third day
        pauses.append(seconds)
        return len(pauses) >= 3

    with _container(site).scope() as registry:
        run = registry.cloudflare_history.run_once(wait)
    assert run.saved == 3
    with engine.connect() as connection:
        totals = connection.execute(
            text("SELECT count(*) FROM cloudflare_daily_stats WHERE kind = 'total'")
        ).scalar()
    assert totals == 3


def test_the_history_page_sums_the_kept_days_and_escapes_cloudflares_names(site: Site) -> None:
    for day, views in ((date(2026, 10, 30), 5), (date(2026, 11, 2), 7), (date(2026, 11, 3), 9)):
        _keep(
            site,
            day,
            [
                CloudflareRow("total", "*", views, 2),
                CloudflareRow("pages", "/<script>alert(1)</script>", views, 2),
                CloudflareRow("countries", "TR", views, 2),
            ],
        )
    page = site.superadmin().page("/admin/cloudflare?bas=2026-10-01&bit=2026-11-30")
    assert SOURCE_NOTE in page
    assert ">21<" in page and ">6<" in page  # 5 + 7 + 9 page views, 3 x 2 visits
    assert "Ekim 2026" in page and "Kas" + I_DOTLESS + "m 2026" in page
    assert "<script>alert(1)" not in page and "&lt;script&gt;alert(1)" in page
    assert ">TR<" in page
    assert "03.11.2026" in page  # 61 days: the daily table shows


def test_a_bad_range_shows_the_default_with_a_notice(site: Site) -> None:
    page = site.superadmin().page("/admin/cloudflare?bas=2026-05-01&bit=2026-04-01")
    assert "Tarih aral" + I_DOTLESS + "\u011f" + I_DOTLESS + " ge\u00e7ersizdi" in page


def test_an_editor_may_open_the_history_page(site: Site) -> None:
    editor = site.signed_in("editor")
    assert SOURCE_NOTE in editor.page("/admin/cloudflare")


def test_without_the_token_the_dashboard_says_so_and_shows_no_counts_of_its_own(
    site: Site,
) -> None:
    visitor = site.browser()
    assert visitor.get("/").status_code == 200
    dashboard = site.superadmin().page("/admin")
    assert SOURCE_NOTE in dashboard
    assert "Cloudflare anahtar" + I_DOTLESS + " tan" + I_DOTLESS + "ml" + I_DOTLESS in dashboard
    # The site's own page counter is gone from the dashboard.
    assert "G" + chr(0xFC) + "nl" + chr(0xFC) + "k sayfa g" + chr(0xF6) not in dashboard
    assert "Hen" + chr(0xFC) + "z kay" + I_DOTLESS + "tl" + I_DOTLESS + " g" in dashboard


def test_with_cloudflare_the_dashboard_shows_its_visits_and_the_kept_days(site: Site) -> None:
    _use(site, _Cloudflare())
    yesterday = Clock().today() - timedelta(days=1)
    _keep(site, yesterday, [CloudflareRow("total", "*", 88, 77)])
    dashboard = site.superadmin().page("/admin")
    assert ">1234<" in dashboard and ">4321<" in dashboard and "/live-page" in dashboard
    assert ">77<" in dashboard and 'href="/admin/cloudflare"' in dashboard


def test_when_cloudflare_fails_the_dashboard_says_so(site: Site) -> None:
    _use(site, _Cloudflare("auth"))
    dashboard = site.superadmin().page("/admin")
    assert "kabul edilmedi" in dashboard and ">1234<" not in dashboard
