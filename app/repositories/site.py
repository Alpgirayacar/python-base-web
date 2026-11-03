from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.pagination import Page, PageRequest
from app.models.site import ContactMessage, Redirect, SiteEventDaily, SiteSetting
from app.repositories.base import SqlRepository


class ContactMessageRepository(SqlRepository[ContactMessage]):
    model = ContactMessage

    def search(self, status: str | None, page: PageRequest) -> Page[ContactMessage]:
        query = select(ContactMessage)
        if status is not None:
            query = query.where(ContactMessage.status == status)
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
