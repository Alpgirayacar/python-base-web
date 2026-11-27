"""Visitor numbers from Cloudflare Web Analytics (spec 0002, ported from bizesor spec 0026).

The site does not count visits itself (spec 0002 CB-1): telling a real person from a bot on the
server is guesswork, while Cloudflare counts only pages a real browser ran its beacon on and drops
known bots. Two ways in:

- `CloudflareStatsService.report(days)`: the last N days asked live (10-minute cache).
- `CloudflareHistorySync.run_once`: each day's numbers written to `cloudflare_daily_stats`, for
  good. Cloudflare keeps about 184 days; what is stored here stays.

Without the three settings (token, account id, site tag) both say "off"; when Cloudflare fails
the panel says so and never shows made-up or old numbers as current. The token is never logged.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from app.core.clock import LOCAL_ZONE, Clock
from app.integrations.cloudflare import (
    DIMENSIONS,
    HISTORY_TOP,
    CachedCloudflare,
    CloudflareSummary,
    CloudflareUnavailableError,
)
from app.models.site import (
    CF_KEY_MAX_LENGTH,
    CF_LIST_KINDS,
    CF_ROWS_PER_KIND,
    CF_TOTAL,
    CF_TOTAL_KEY,
)
from app.repositories.site import CloudflareRow
from app.repositories.unit_of_work import UnitOfWork

logger = logging.getLogger("app.cloudflare")

OFF = "off"
OK = "ok"
FAILED = "failed"

# Cloudflare's own limit is ~184 days (notOlderThan, measured in ST on 2026-11-05); a margin.
RETENTION_DAYS = 182
# Cloudflare adds late reports for a few hours: the last days are fetched again every run.
REFRESH_DAYS = 2
HISTORY_LIST_TOP = 10
DAILY_TABLE_MAX_DAYS = 93
RANGE_MAX_DAYS = 3660
RANGE_INVALID = "invalid"
RANGE_TOO_LONG = "too_long"


@dataclass(frozen=True)
class CloudflareReport:
    state: str
    summary: CloudflareSummary | None = None
    error: str = ""


class HistoryPlanner:
    """Which days to ask Cloudflare for, and one local day's window. Pure rules."""

    @staticmethod
    def oldest(today: date) -> date:
        return today - timedelta(days=RETENTION_DAYS)

    @classmethod
    def days_to_fetch(cls, today: date, stored: set[date]) -> list[date]:
        """Newest first, so a run cut short has saved the most useful days. Today is never
        fetched (it is not over); the last REFRESH_DAYS days always are; older ones only when
        missing."""
        days = []
        day = today - timedelta(days=1)
        while day >= cls.oldest(today):
            if day >= today - timedelta(days=REFRESH_DAYS) or day not in stored:
                days.append(day)
            day -= timedelta(days=1)
        return days

    @staticmethod
    def window(day: date) -> tuple[datetime, datetime]:
        """The local (Istanbul) day: its first second and its last second, both included."""
        start = datetime.combine(day, time.min, tzinfo=LOCAL_ZONE)
        return start, start + timedelta(days=1, seconds=-1)

    @staticmethod
    def rows(summary: CloudflareSummary) -> list[CloudflareRow]:
        rows = [CloudflareRow(CF_TOTAL, CF_TOTAL_KEY, summary.page_views, summary.visits)]
        for kind in CF_LIST_KINDS:
            for item in summary.lists.get(kind, [])[:CF_ROWS_PER_KIND]:
                key = item.name[:CF_KEY_MAX_LENGTH]
                rows.append(CloudflareRow(kind, key, item.count, item.visits))
        return _without_repeated_keys(rows)


def _without_repeated_keys(rows: list[CloudflareRow]) -> list[CloudflareRow]:
    """Two names cut to the same key would break the (day, kind, key) rule: they are added."""
    merged: dict[tuple[str, str], CloudflareRow] = {}
    for row in rows:
        seen = merged.get((row.kind, row.key))
        if seen is not None:
            row = CloudflareRow(
                row.kind, row.key, seen.page_views + row.page_views, seen.visits + row.visits
            )
        merged[(row.kind, row.key)] = row
    return list(merged.values())


@dataclass(frozen=True)
class HistoryRange:
    """The history page's dates. Form values are not trusted: a bad pair falls back to the
    default (the last 12 calendar months up to yesterday) with a notice."""

    first: date
    last: date
    notice: str = ""

    @staticmethod
    def default(today: date) -> HistoryRange:
        last = today - timedelta(days=1)
        month = last.month - 11
        year = last.year + (month - 1) // 12
        return HistoryRange(date(year, (month - 1) % 12 + 1, 1), last)

    @classmethod
    def resolve(cls, first: str, last: str, today: date) -> HistoryRange:
        if not first.strip() and not last.strip():
            return cls.default(today)
        try:
            start, end = date.fromisoformat(first.strip()), date.fromisoformat(last.strip())
        except ValueError:
            return cls._fallback(today, RANGE_INVALID)
        if end < start:
            return cls._fallback(today, RANGE_INVALID)
        if (end - start).days > RANGE_MAX_DAYS:
            return cls._fallback(today, RANGE_TOO_LONG)
        return HistoryRange(start, end)

    @classmethod
    def _fallback(cls, today: date, notice: str) -> HistoryRange:
        default = cls.default(today)
        return HistoryRange(default.first, default.last, notice)

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1


@dataclass(frozen=True)
class HistoryRun:
    """What one run did (for the log and the tests)."""

    skipped: str = ""
    planned: int = 0
    saved: int = 0
    failed: int = 0
    stopped: str = ""


SKIPPED_OFF = "off"


class CloudflareHistorySync:
    """One run: ask which days are kept, plan, then ask Cloudflare day by day and keep each day.

    A refused token stops the run (asking again would only be refused again); a passing error
    skips that day, the next run tries it again. `wait(seconds)` pauses between days and returns
    True when the application is stopping."""

    def __init__(self, uow: UnitOfWork, cloudflare: CachedCloudflare | None, clock: Clock) -> None:
        self._uow = uow
        self._cloudflare = cloudflare
        self._clock = clock

    def run_once(self, wait: Callable[[float], bool], pause: float = 1.0) -> HistoryRun:
        if self._cloudflare is None:
            return HistoryRun(skipped=SKIPPED_OFF)
        today = self._clock.today()
        stored = self._uow.cloudflare_stats.stored_days(HistoryPlanner.oldest(today), today)
        self._uow.rollback()  # end the read transaction: the run takes minutes
        plan = HistoryPlanner.days_to_fetch(today, stored)
        saved = failed = 0
        stopped = ""
        for day in plan:
            start, end = HistoryPlanner.window(day)
            try:
                summary = self._cloudflare.uncached(start, end, HISTORY_TOP)
            except CloudflareUnavailableError as exc:
                if exc.code == "auth":
                    stopped = exc.code
                    logger.warning("cloudflare history stopped: %s", exc.code)
                    break
                failed += 1
                logger.warning("cloudflare day %s not fetched: %s", day.isoformat(), exc.code)
            else:
                self._uow.cloudflare_stats.replace_day(
                    day, HistoryPlanner.rows(summary), self._clock.now()
                )
                self._uow.commit()
                saved += 1
            if wait(pause):
                break
        return HistoryRun(planned=len(plan), saved=saved, failed=failed, stopped=stopped)


@dataclass(frozen=True)
class CloudflareHistory:
    """The kept numbers of a date range, for the panel."""

    range: HistoryRange
    page_views: int
    visits: int
    per_day: list[dict[str, Any]]
    per_month: list[dict[str, Any]]
    lists: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    first_kept: date | None = None
    last_kept: date | None = None
    fetched_at: datetime | None = None

    @property
    def missing_days(self) -> int:
        return self.range.days - len(self.per_day)

    @property
    def shows_days(self) -> bool:
        return self.range.days <= DAILY_TABLE_MAX_DAYS


class CloudflareStatsService:
    def __init__(self, client: CachedCloudflare | None, clock: Clock, uow: UnitOfWork) -> None:
        self._client = client
        self._clock = clock
        self._uow = uow

    @property
    def configured(self) -> bool:
        return self._client is not None

    def today(self) -> date:
        return self._clock.today()

    def report(self, days: int) -> CloudflareReport:
        if self._client is None:
            return CloudflareReport(OFF)
        end = self._clock.now()
        try:
            found = self._client.summary(days, end - timedelta(days=days), end)
        except CloudflareUnavailableError as exc:
            logger.warning("cloudflare analytics unavailable: %s", exc.code)
            return CloudflareReport(FAILED, error=exc.code)
        return CloudflareReport(OK, summary=found)

    def history(self, wanted: HistoryRange) -> CloudflareHistory:
        stats = self._uow.cloudflare_stats
        per_day: list[dict[str, Any]] = [
            {"day": day, "page_views": views, "visits": visits}
            for day, views, visits in stats.per_day(wanted.first, wanted.last)
        ]
        months: dict[date, dict[str, Any]] = {}
        for row in per_day:
            key = row["day"].replace(day=1)
            month = months.setdefault(key, {"month": key, "page_views": 0, "visits": 0})
            month["page_views"] += row["page_views"]
            month["visits"] += row["visits"]
        lists = {
            kind: [
                {"name": name, "count": views, "visits": visits}
                for name, views, visits in stats.top(
                    kind, wanted.first, wanted.last, HISTORY_LIST_TOP
                )
            ]
            for kind in DIMENSIONS
        }
        first_kept, last_kept, fetched_at = stats.bounds()
        return CloudflareHistory(
            range=wanted,
            page_views=sum(row["page_views"] for row in per_day),
            visits=sum(row["visits"] for row in per_day),
            per_day=per_day,
            per_month=list(months.values()),
            lists=lists,
            first_kept=first_kept,
            last_kept=last_kept,
            fetched_at=fetched_at,
        )
