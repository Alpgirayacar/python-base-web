"""Site-wide use cases: contact form, editable settings, redirects, visit statistics, audit log."""

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.core.clock import Clock
from app.core.errors import NotFoundError, RuleViolationError, TooManyRequestsError
from app.core.pagination import Page, PageRequest
from app.integrations.captcha import CaptchaVerifier
from app.models.catalog import Product
from app.models.site import (
    DEVICES,
    EVENT_CLICK,
    EVENT_KINDS,
    EVENT_NAME_MAX_LENGTH,
    EVENT_PAGE,
    MESSAGE_STATUSES,
    SETTING_KEY_PATTERN,
    ContactMessage,
    Redirect,
    SiteSetting,
)
from app.models.users import AuditLog
from app.repositories.site import EventTotal
from app.repositories.unit_of_work import UnitOfWork

# The codes under names the HTTP layers may import (they may not import app.models: FD-2).
CLICK = EVENT_CLICK
PAGE = EVENT_PAGE
MESSAGE_STATES = MESSAGE_STATUSES

# --- contact -----------------------------------------------------------------------

MESSAGES_PER_ADDRESS_PER_DAY = 5


@dataclass(frozen=True)
class ContactInput:
    name: str
    email: str
    body: str
    subject: str = ""
    captcha_token: str = ""
    # Spec 0003: the slug of the product asked about; unknown or unpublished = a general message.
    product: str = ""


class ContactService:
    def __init__(self, uow: UnitOfWork, captcha: CaptchaVerifier, clock: Clock) -> None:
        self._uow = uow
        self._captcha = captcha
        self._clock = clock

    def submit(self, data: ContactInput, remote_ip: str | None) -> ContactMessage:
        if not self._captcha.verify(data.captcha_token, remote_ip):
            raise RuleViolationError("captcha_failed")
        email = data.email.strip().lower()
        since = self._clock.now() - timedelta(days=1)
        if (
            self._uow.contact_messages.count_from_since(email, since)
            >= MESSAGES_PER_ADDRESS_PER_DAY
        ):
            raise TooManyRequestsError("too_many_messages")
        message = self._uow.contact_messages.add(
            ContactMessage(
                name=data.name.strip(),
                email=email,
                subject=data.subject.strip(),
                body=data.body.strip(),
                product=self._published_product(data.product.strip()),
            )
        )
        self._uow.commit()
        return message

    def search(
        self, status: str | None, page: PageRequest, product: str | None = None
    ) -> Page[ContactMessage]:
        """Messages, newest first; `product` (a slug) keeps those about that product."""
        product_id = None
        if product:
            found = self._uow.products.by_slug(product)
            if found is None:
                return Page([], 0, page.limit, page.offset)
            product_id = found.id
        return self._uow.contact_messages.search(status, page, product_id)

    def _published_product(self, slug: str) -> Product | None:
        found = self._uow.products.by_slug(slug) if slug else None
        return found if found is not None and found.is_published else None

    def get(self, message_id: int) -> ContactMessage:
        found = self._uow.contact_messages.get(message_id)
        if found is None:
            raise NotFoundError("message", message_id)
        return found

    def set_status(self, message_id: int, status: str) -> ContactMessage:
        if status not in MESSAGE_STATUSES:
            raise RuleViolationError("status_invalid")
        message = self.get(message_id)
        message.status = status
        self._uow.commit()
        return message

    def delete(self, message_id: int) -> None:
        self._uow.contact_messages.delete(self.get(message_id))
        self._uow.commit()


# --- moved addresses ---------------------------------------------------------------


def move_address(uow: UnitOfWork, old_path: str, new_path: str) -> None:
    """A published page moved (its slug changed): the old address answers 301 to the new one.

    Earlier redirects to the old address are pointed at the new one, so a chain stays one hop;
    a redirect away from the new address (the page moves back) is dropped. The caller commits.
    """
    redirects = uow.redirects
    stale = redirects.by_source(new_path)
    if stale is not None:
        redirects.delete(stale)
    redirects.retarget(old_path, new_path)
    existing = redirects.by_source(old_path)
    if existing is None:
        redirects.add(Redirect(source_path=old_path, target_path=new_path))
    else:
        existing.target_path = new_path


# --- settings ------------------------------------------------------------------------

SETTING_MAX_BYTES = 32 * 1024
_SETTING_KEY = re.compile(SETTING_KEY_PATTERN)


class SettingsService:
    """Key/value JSON settings the site reads (texts, links, options)."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def all(self) -> dict[str, Any]:
        return self._uow.settings.all_values()

    def put(self, key: str, value: Any) -> SiteSetting:
        if not _SETTING_KEY.fullmatch(key) or len(key) > 100:
            raise RuleViolationError("setting_key_invalid")
        if len(json.dumps(value, ensure_ascii=False).encode()) > SETTING_MAX_BYTES:
            raise RuleViolationError("setting_too_large")
        row = self._uow.settings.by_key(key)
        if row is None:
            row = self._uow.settings.add(SiteSetting(key=key, value=value))
        else:
            row.value = value
        self._uow.commit()
        return row

    def delete(self, key: str) -> None:
        row = self._uow.settings.by_key(key)
        if row is None:
            raise NotFoundError("setting", key)
        self._uow.settings.delete(row)
        self._uow.commit()


# --- redirects -----------------------------------------------------------------------


class RedirectService:
    def __init__(self, uow: UnitOfWork, clock: Clock) -> None:
        self._uow = uow
        self._clock = clock

    def resolve(self, path: str) -> Redirect:
        """The redirect for a site path the site could not serve; counts the hit."""
        found = self._uow.redirects.by_source(path)
        if found is None:
            raise NotFoundError("redirect", path)
        self._uow.redirects.count_hit(found.id, self._clock.now())
        self._uow.commit()
        return found

    def list_page(self, page: PageRequest) -> Page[Redirect]:
        return self._uow.redirects.list_page(page)

    def create(self, source_path: str, target_path: str, status_code: int = 301) -> Redirect:
        for path in (source_path, target_path):
            if not is_site_path(path):
                raise RuleViolationError("path_invalid", "paths start with a single /")
        if self._uow.redirects.by_source(source_path) is not None:
            raise RuleViolationError("redirect_exists")
        row = self._uow.redirects.add(
            Redirect(source_path=source_path, target_path=target_path, status_code=status_code)
        )
        self._uow.commit()
        return row

    def delete(self, redirect_id: int) -> None:
        row = self._uow.redirects.get(redirect_id)
        if row is None:
            raise NotFoundError("redirect", redirect_id)
        self._uow.redirects.delete(row)
        self._uow.commit()


def is_site_path(path: str) -> bool:
    """Same rule as the database CHECK (models.base.site_path)."""
    return (
        path.startswith("/")
        and not path.startswith(("//", "/\\"))
        and not any(ord(char) < 32 or ord(char) == 127 for char in path)
        and len(path) <= 500
    )


# --- statistics ------------------------------------------------------------------------

REPORT_DAY_WINDOW = (timedelta(days=-2), timedelta(days=1))  # a day the site may still report
TOP_LIMIT = 15


@dataclass(frozen=True)
class EventReport:
    day: date
    kind: str
    name: str
    device: str = "desktop"
    source: str = ""
    count: int = 1
    visits: int = 0


class AnalyticsService:
    """Daily page-view and click totals (written by the site's page-view middleware and beacon)."""

    def __init__(self, uow: UnitOfWork, clock: Clock) -> None:
        self._uow = uow
        self._clock = clock

    def record(self, reports: list[EventReport]) -> int:
        today = self._clock.today()
        first, last = today + REPORT_DAY_WINDOW[0], today + REPORT_DAY_WINDOW[1]
        merged: dict[tuple[date, str, str, str, str], list[int]] = {}
        for r in reports:
            if not first <= r.day <= last or r.count <= 0 or r.kind not in EVENT_KINDS:
                continue
            device = r.device if r.device in DEVICES else "desktop"
            key = (r.day, r.kind, r.name[:EVENT_NAME_MAX_LENGTH], device, r.source[:200])
            counts = merged.setdefault(key, [0, 0])
            counts[0] += r.count
            counts[1] += max(0, min(r.visits, r.count))
        totals = [EventTotal(*key, count=c, visits=v) for key, (c, v) in merged.items()]
        self._uow.site_events.add_totals(totals)
        self._uow.commit()
        return len(totals)

    def today(self) -> date:
        return self._clock.today()

    def count(
        self,
        kind: str,
        name: str,
        *,
        device: str = "desktop",
        source: str = "",
        visit: bool = False,
    ) -> None:
        """One page view or click of today (written straight away, see app.web.tracking)."""
        report = EventReport(
            day=self._clock.today(),
            kind=kind,
            name=name,
            device=device,
            source=source,
            count=1,
            visits=1 if visit else 0,
        )
        self.record([report])

    def summary(self, days: int) -> dict[str, Any]:
        first = self._clock.today() - timedelta(days=days - 1)
        events = self._uow.site_events
        return {
            "days": days,
            "pages_per_day": [
                {"day": d, "views": int(c), "visits": int(v)}
                for d, c, v in events.per_day(EVENT_PAGE, first)
            ],
            "top_pages": [
                {"name": n, "count": int(c)}
                for n, c in events.top(EVENT_PAGE, "name", first, TOP_LIMIT)
            ],
            "top_clicks": [
                {"name": n, "count": int(c)}
                for n, c in events.top(EVENT_CLICK, "name", first, TOP_LIMIT)
            ],
            "devices": [
                {"name": n, "count": int(c)} for n, c in events.top(EVENT_PAGE, "device", first, 5)
            ],
            "sources": [
                {"name": n, "count": int(c)}
                for n, c in events.top(EVENT_PAGE, "source", first, TOP_LIMIT)
            ],
        }


# --- audit log ---------------------------------------------------------------------------


class AuditService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def record(self, email: str, role: str, method: str, path: str, status: int) -> None:
        self._uow.audit_log.add(
            AuditLog(email=email, role=role, method=method, path=path[:500], status=status)
        )
        self._uow.commit()

    def recent(self, limit: int = 100) -> list[AuditLog]:
        return self._uow.audit_log.recent(limit)
