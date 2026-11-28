from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.pagination import Page, PageRequest
from app.models.site import (
    CF_TOTAL,
    CloudflareDailyStat,
    ContactMessage,
    Redirect,
    SiteEventDaily,
    SiteSetting,
)
from app.repositories.base import SqlRepository


class ContactMessageRepository(SqlRepository[ContactMessage]):
    model = ContactMessage

    def search(
        self, status: str | None, page: PageRequest, product_id: int | None = None
    ) -> Page[ContactMessage]:
        query = select(ContactMessage)
        if status is not None:
            query = query.where(ContactMessage.status == status)
        if product_id is not None:
            query = query.where(ContactMessage.product_id == product_id)
        return self.paginate(query.order_by(ContactMessage.created_at.desc()), page)

    def count_from_since(self, email: str, since: datetime) -> int:
        query = select(func.count()).where(
            ContactMessage.email == email, ContactMessage.created_at >= since
        )
        return self.session.scalar(query) or 0


class SiteSettingRepository(SqlRepository[SiteSetting]):
    model = SiteSetting

    def by_key(self, key: str) -> SiteSetting | None:
        return self.session.get(SiteSetting, key)

    def all_values(self) -> dict[str, Any]:
        return {row.key: row.value for row in self.session.scalars(select(SiteSetting))}


class RedirectRepository(SqlRepository[Redirect]):
    model = Redirect

    def by_source(self, path: str) -> Redirect | None:
        return self.get_by(source_path=path)

    def list_page(self, page: PageRequest) -> Page[Redirect]:
        return self.paginate(select(Redirect).order_by(Redirect.source_path), page)

    def retarget(self, old_target: str, new_target: str) -> None:
        """Keeps chains one hop long: whatever pointed at the old address points at the new one."""
        self.session.execute(
            update(Redirect)
            .where(Redirect.target_path == old_target)
            .values(target_path=new_target)
        )

    def count_hit(self, redirect_id: int, now: datetime) -> None:
        self.session.execute(
            update(Redirect)
            .where(Redirect.id == redirect_id)
            .values(hit_count=Redirect.hit_count + 1, last_hit_at=now)
        )


@dataclass(frozen=True)
class EventTotal:
    day: date
    kind: str
    name: str
    device: str
    source: str
    count: int
    visits: int


class SiteEventRepository(SqlRepository[SiteEventDaily]):
    model = SiteEventDaily

    def add_totals(self, totals: list[EventTotal]) -> None:
        if not totals:
            return
        statement = insert(SiteEventDaily).values(
            [
                {
                    "day": t.day,
                    "kind": t.kind,
                    "name": t.name,
                    "device": t.device,
                    "source": t.source,
                    "count": t.count,
                    "visits": t.visits,
                }
                for t in totals
            ]
        )
        statement = statement.on_conflict_do_update(
            constraint="uq_site_events_daily_row",
            set_={
                "count": SiteEventDaily.count + statement.excluded.count,
                "visits": SiteEventDaily.visits + statement.excluded.visits,
            },
        )
        self.session.execute(statement)

    def per_day(self, kind: str, first: date) -> list[tuple[date, int, int]]:
        query = (
            select(
                SiteEventDaily.day, func.sum(SiteEventDaily.count), func.sum(SiteEventDaily.visits)
            )
            .where(SiteEventDaily.kind == kind, SiteEventDaily.day >= first)
            .group_by(SiteEventDaily.day)
            .order_by(SiteEventDaily.day)
        )
        return [(row[0], int(row[1]), int(row[2])) for row in self.session.execute(query)]

    def top(self, kind: str, column: str, first: date, limit: int) -> list[tuple[str, int]]:
        field = getattr(SiteEventDaily, column)
        total = func.sum(SiteEventDaily.count)
        query = (
            select(field, total)
            .where(SiteEventDaily.kind == kind, SiteEventDaily.day >= first)
            .group_by(field)
            .order_by(total.desc(), field)
            .limit(limit)
        )
        return [(str(row[0]), int(row[1])) for row in self.session.execute(query)]


@dataclass(frozen=True)
class CloudflareRow:
    """One number of one day as Cloudflare gave it (spec 0002)."""

    kind: str
    key: str
    page_views: int
    visits: int


class CloudflareStatRepository(SqlRepository[CloudflareDailyStat]):
    model = CloudflareDailyStat

    def replace_day(self, day: date, rows: list[CloudflareRow], fetched_at: datetime) -> None:
        """The day's rows instead of the ones kept before: a day fetched again never doubles."""
        self.session.execute(delete(CloudflareDailyStat).where(CloudflareDailyStat.day == day))
        self.session.add_all(
            CloudflareDailyStat(
                day=day,
                kind=row.kind,
                key=row.key,
                page_views=row.page_views,
                visits=row.visits,
                fetched_at=fetched_at,
            )
            for row in rows
        )

    def stored_days(self, first: date, last: date) -> set[date]:
        query = select(CloudflareDailyStat.day).where(
            CloudflareDailyStat.kind == CF_TOTAL,
            CloudflareDailyStat.day.between(first, last),
        )
        return set(self.session.scalars(query))

    def per_day(self, first: date, last: date) -> list[tuple[date, int, int]]:
        query = (
            select(
                CloudflareDailyStat.day,
                CloudflareDailyStat.page_views,
                CloudflareDailyStat.visits,
            )
            .where(
                CloudflareDailyStat.kind == CF_TOTAL, CloudflareDailyStat.day.between(first, last)
            )
            .order_by(CloudflareDailyStat.day)
        )
        return [(row[0], int(row[1]), int(row[2])) for row in self.session.execute(query)]

    def top(self, kind: str, first: date, last: date, limit: int) -> list[tuple[str, int, int]]:
        """A list kind summed over the days (only each day's kept top rows are summed)."""
        views = func.sum(CloudflareDailyStat.page_views)
        query = (
            select(CloudflareDailyStat.key, views, func.sum(CloudflareDailyStat.visits))
            .where(CloudflareDailyStat.kind == kind, CloudflareDailyStat.day.between(first, last))
            .group_by(CloudflareDailyStat.key)
            .order_by(views.desc(), CloudflareDailyStat.key)
            .limit(limit)
        )
        return [(row[0], int(row[1]), int(row[2])) for row in self.session.execute(query)]

    def bounds(self) -> tuple[date | None, date | None, datetime | None]:
        """The first and last kept day and the latest fetch."""
        query = select(
            func.min(CloudflareDailyStat.day),
            func.max(CloudflareDailyStat.day),
            func.max(CloudflareDailyStat.fetched_at),
        ).where(CloudflareDailyStat.kind == CF_TOTAL)
        first, last, fetched = self.session.execute(query).one()
        return first, last, fetched
