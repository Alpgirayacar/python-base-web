"""Spec 0002 (from bizesor spec 0026): Cloudflare's daily numbers kept for good, and the click
filter."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from starlette.requests import Request

from app.core.clock import FixedClock
from app.integrations.cloudflare import (
    CachedCloudflare,
    CloudflareSummary,
    CloudflareUnavailableError,
    CountedName,
    build_query,
)
from app.models.site import CF_KEY_MAX_LENGTH, CF_ROWS_PER_KIND
from app.repositories.site import CloudflareRow
from app.service.cloudflare import (
    REFRESH_DAYS,
    RETENTION_DAYS,
    SKIPPED_OFF,
    CloudflareHistorySync,
    HistoryPlanner,
    HistoryRange,
)
from app.web.tracking import CLICK_REPEAT_SECONDS, ClickFilter

ACCOUNT = "0123456789abcdef0123456789abcdef"
SITE = "fedcba9876543210fedcba9876543210"
# 2026-11-27 10:00 in Istanbul (UTC+3).
NOW = datetime(2026, 11, 27, 7, 0, tzinfo=UTC)
TODAY = date(2026, 11, 27)


# --- planner (CB-3) -----------------------------------------------------------------------------


def test_the_first_run_plans_every_day_cloudflare_still_has_newest_first_without_today() -> None:
    days = HistoryPlanner.days_to_fetch(TODAY, set())
    assert len(days) == RETENTION_DAYS
    assert days[0] == TODAY - timedelta(days=1) and days[-1] == TODAY - timedelta(RETENTION_DAYS)
    assert TODAY not in days and days == sorted(days, reverse=True)


def test_later_runs_fetch_the_last_two_days_again_and_only_the_missing_older_ones() -> None:
    stored = {TODAY - timedelta(days=n) for n in range(1, RETENTION_DAYS + 1)}
    stored.discard(TODAY - timedelta(days=40))
    days = HistoryPlanner.days_to_fetch(TODAY, stored)
    recent = [TODAY - timedelta(days=n) for n in range(1, REFRESH_DAYS + 1)]
    assert days == [*recent, TODAY - timedelta(days=40)]


def test_a_day_window_is_the_istanbul_day_and_the_query_asks_it_in_utc() -> None:
    start, end = HistoryPlanner.window(date(2026, 11, 26))
    query = build_query(ACCOUNT, SITE, start, end, top=100)
    assert 'datetime_geq: "2026-11-25T21:00:00Z"' in query
    assert 'datetime_leq: "2026-11-26T20:59:59Z"' in query
    assert "limit: 100," in query


def test_rows_keep_the_total_and_the_top_rows_of_each_list_with_cut_keys_added() -> None:
    long_name = "/" + "a" * (CF_KEY_MAX_LENGTH + 20)
    pages = [CountedName(long_name + "x", 2, 1), CountedName(long_name + "y", 3, 2)]
    pages += [CountedName(f"/p{n}", 1, 1) for n in range(CF_ROWS_PER_KIND + 5)]
    summary = CloudflareSummary(page_views=50, visits=20, lists={"pages": pages})
    rows = HistoryPlanner.rows(summary)
    assert rows[0] == CloudflareRow("total", "*", 50, 20)
    cut = [row for row in rows if row.kind == "pages" and len(row.key) == CF_KEY_MAX_LENGTH]
    assert cut == [CloudflareRow("pages", long_name[:CF_KEY_MAX_LENGTH], 5, 3)]
    assert len([row for row in rows if row.kind == "pages"]) == CF_ROWS_PER_KIND - 1


# --- date range of the history page (CB-5) ------------------------------------------------------


def test_the_default_range_is_the_last_twelve_calendar_months_up_to_yesterday() -> None:
    assert HistoryRange.resolve("", "", TODAY) == HistoryRange(
        date(2025, 12, 1), date(2026, 11, 26)
    )
    january = HistoryRange.default(date(2026, 1, 1))
    assert january == HistoryRange(date(2025, 1, 1), date(2025, 12, 31))


@pytest.mark.parametrize(
    ("first", "last", "notice"),
    [
        ("2026-13-01", "2026-12-01", "invalid"),
        ("2026-05-01", "2026-04-01", "invalid"),
        ("2010-01-01", "2026-01-01", "too_long"),
        ("<script>", "", "invalid"),
    ],
)
def test_a_bad_range_falls_back_to_the_default_with_a_notice(
    first: str, last: str, notice: str
) -> None:
    found = HistoryRange.resolve(first, last, TODAY)
    assert (found.first, found.last, found.notice) == (
        date(2025, 12, 1),
        TODAY - timedelta(1),
        notice,
    )


def test_a_good_range_is_kept() -> None:
    assert HistoryRange.resolve("2026-03-01", "2026-03-31", TODAY) == HistoryRange(
        date(2026, 3, 1), date(2026, 3, 31)
    )


# --- one run (CB-3) -----------------------------------------------------------------------------


class _Stats:
    def __init__(self, stored: set[date]) -> None:
        self.stored = stored
        self.saved: dict[date, list[CloudflareRow]] = {}

    def stored_days(self, first: date, last: date) -> set[date]:
        return self.stored

    def replace_day(self, day: date, rows: list[CloudflareRow], fetched_at: datetime) -> None:
        self.saved[day] = rows


class _Uow:
    def __init__(self, stored: set[date]) -> None:
        self.cloudflare_stats = _Stats(stored)
        self.commits = 0

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        pass


class _Cloudflare:
    def __init__(self, failures: dict[date, str] | None = None) -> None:
        self.failures = failures or {}
        self.asked: list[date] = []

    def summary(self, start: datetime, end: datetime, top: int = 10) -> CloudflareSummary:
        day = start.date()
        self.asked.append(day)
        if day in self.failures:
            raise CloudflareUnavailableError(self.failures[day])
        return CloudflareSummary(page_views=day.day, visits=1)


def _sync(uow: _Uow, cloudflare: _Cloudflare | None) -> CloudflareHistorySync:
    cached = CachedCloudflare(cloudflare) if cloudflare else None  # type: ignore[arg-type]
    return CloudflareHistorySync(uow, cached, FixedClock(NOW))  # type: ignore[arg-type]


def _all_but_recent() -> set[date]:
    return {TODAY - timedelta(days=n) for n in range(REFRESH_DAYS + 1, RETENTION_DAYS + 1)}


def test_without_the_settings_a_run_does_nothing() -> None:
    assert _sync(_Uow(set()), None).run_once(lambda _: False).skipped == SKIPPED_OFF


def test_a_run_saves_each_planned_day_and_commits_it() -> None:
    uow, cloudflare = _Uow(_all_but_recent()), _Cloudflare()
    run = _sync(uow, cloudflare).run_once(lambda _: False)
    assert (run.planned, run.saved, run.failed, run.stopped) == (2, 2, 0, "")
    yesterday = TODAY - timedelta(days=1)
    assert uow.cloudflare_stats.saved[yesterday][0] == CloudflareRow("total", "*", 26, 1)
    assert uow.commits == 2


def test_a_passing_error_skips_the_day_and_a_refused_token_stops_the_run() -> None:
    yesterday, before = TODAY - timedelta(days=1), TODAY - timedelta(days=2)
    uow, cloudflare = _Uow(_all_but_recent()), _Cloudflare({yesterday: "http"})
    run = _sync(uow, cloudflare).run_once(lambda _: False)
    assert (run.saved, run.failed) == (1, 1) and list(uow.cloudflare_stats.saved) == [before]
    refused = _Cloudflare({yesterday: "auth"})
    run = _sync(_Uow(set()), refused).run_once(lambda _: False)
    assert run.stopped == "auth" and run.saved == 0 and refused.asked == [yesterday]


def test_a_run_ends_between_two_days_when_the_application_stops() -> None:
    cloudflare = _Cloudflare()
    run = _sync(_Uow(set()), cloudflare).run_once(lambda _: True)
    assert run.saved == 1 and len(cloudflare.asked) == 1


# --- click filter (CB-6) ------------------------------------------------------------------------


def _request(headers: dict[str, str], ip: str = "81.214.10.20") -> Request:
    scope: dict[str, Any] = {
        "type": "http",
        "method": "POST",
        "path": "/e",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (ip, 1234),
    }
    return Request(scope)


@pytest.mark.parametrize(
    ("headers", "same"),
    [
        ({"sec-fetch-site": "same-origin"}, True),
        ({"sec-fetch-site": "cross-site", "origin": "https://www.example.com"}, False),
        ({"sec-fetch-site": "none"}, False),
        ({"origin": "https://www.example.com", "host": "www.example.com"}, True),
        ({"origin": "https://other-site.example", "host": "www.example.com"}, False),
        ({"host": "www.example.com"}, False),
    ],
)
def test_only_requests_from_this_sites_pages_count(headers: dict[str, str], same: bool) -> None:
    assert ClickFilter.same_origin(_request(headers)) is same


@pytest.mark.parametrize(
    ("ip", "private"),
    [
        ("127.0.0.1", True),
        ("172.18.0.5", True),
        ("10.1.2.3", True),
        ("192.168.1.9", True),
        ("::1", True),
        ("fd00::1", True),
        ("81.214.10.20", False),
        ("2a02:4780::1", False),
        ("testclient", False),
    ],
)
def test_private_addresses_never_count(ip: str, private: bool) -> None:
    assert ClickFilter.private(ip) is private


def test_the_same_click_within_two_seconds_counts_once() -> None:
    moment = [100.0]
    clicks = ClickFilter(now=lambda: moment[0])
    assert clicks.repeat("a", "share") is False
    moment[0] += CLICK_REPEAT_SECONDS / 2
    assert clicks.repeat("a", "share") is True
    assert clicks.repeat("a", "nav") is False and clicks.repeat("b", "share") is False
    moment[0] += CLICK_REPEAT_SECONDS
    assert clicks.repeat("a", "share") is False
