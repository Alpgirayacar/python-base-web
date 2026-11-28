"""Site-wide records: contact messages, editable settings, redirects, visit and click totals."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    CODE_MAX_LENGTH,
    EMAIL_MAX_LENGTH,
    NAME_MAX_LENGTH,
    PATH_MAX_LENGTH,
    Base,
    Entity,
    TimestampMixin,
    not_blank,
    one_of,
    site_path,
)
from app.models.catalog import Product

MESSAGE_NEW = "new"
MESSAGE_READ = "read"
MESSAGE_ARCHIVED = "archived"
MESSAGE_STATUSES = (MESSAGE_NEW, MESSAGE_READ, MESSAGE_ARCHIVED)
SUBJECT_MAX_LENGTH = 200
MESSAGE_MAX_LENGTH = 5000


class ContactMessage(TimestampMixin, Entity):
    __tablename__ = "contact_messages"
    __table_args__ = (
        CheckConstraint(one_of("status", MESSAGE_STATUSES), name="status_valid"),
        CheckConstraint(not_blank("body"), name="body_not_blank"),
    )

    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH))
    email: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH))
    subject: Mapped[str] = mapped_column(String(SUBJECT_MAX_LENGTH), default="")
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH), default=MESSAGE_NEW, index=True)
    # Spec 0003: the product the visitor asked about ("Contact us about this product"), if any.
    product_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="SET NULL"), index=True
    )

    product: Mapped[Product | None] = relationship(lazy="joined")


SETTING_KEY_PATTERN = "^[a-z0-9]+([._][a-z0-9]+)*$"
SETTING_KEY_MAX_LENGTH = 100


class SiteSetting(TimestampMixin, Base):
    """Editable texts and options of the site, one JSON value per key (e.g. "home.hero")."""

    __tablename__ = "site_settings"
    __table_args__ = (CheckConstraint(f"key ~ '{SETTING_KEY_PATTERN}'", name="key_format"),)

    key: Mapped[str] = mapped_column(String(SETTING_KEY_MAX_LENGTH), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)


REDIRECT_STATUSES = (301, 302)


class Redirect(TimestampMixin, Entity):
    """An old address of the site and where it lives now; both are site paths (no open redirect)."""

    __tablename__ = "redirects"
    __table_args__ = (
        CheckConstraint(site_path("source_path"), name="source_is_site_path"),
        CheckConstraint(site_path("target_path"), name="target_is_site_path"),
        CheckConstraint("source_path <> target_path", name="not_to_itself"),
        CheckConstraint("status_code IN (301, 302)", name="status_code_valid"),
    )

    source_path: Mapped[str] = mapped_column(String(PATH_MAX_LENGTH), unique=True)
    target_path: Mapped[str] = mapped_column(String(PATH_MAX_LENGTH))
    status_code: Mapped[int] = mapped_column(Integer, default=301)
    hit_count: Mapped[int] = mapped_column(BigInteger, default=0)
    last_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


EVENT_PAGE = "page"
EVENT_CLICK = "click"
EVENT_KINDS = (EVENT_PAGE, EVENT_CLICK)
EVENT_NAME_MAX_LENGTH = 300
DEVICE_DESKTOP = "desktop"
DEVICE_MOBILE = "mobile"
DEVICE_TABLET = "tablet"
DEVICES = (DEVICE_DESKTOP, DEVICE_MOBILE, DEVICE_TABLET)


class SiteEventDaily(Entity):
    """Daily totals of page views and clicks. Nothing identifies a visitor: no IP, id or cookie.

    `name` is the page path for a page view and the click name (from the site's allow-list) for a
    click; `visits` counts the first event of a visitor's day, as the site reports it.
    """

    __tablename__ = "site_events_daily"
    __table_args__ = (
        CheckConstraint(one_of("kind", EVENT_KINDS), name="kind_valid"),
        CheckConstraint(one_of("device", DEVICES), name="device_valid"),
        CheckConstraint("count >= 0 AND visits >= 0 AND visits <= count", name="counts_valid"),
        UniqueConstraint(
            "day", "kind", "name", "device", "source", name="uq_site_events_daily_row"
        ),
    )

    day: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH))
    name: Mapped[str] = mapped_column(String(EVENT_NAME_MAX_LENGTH))
    device: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH), default=DEVICE_DESKTOP)
    # The referring host of a page view ("" = direct or this site).
    source: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), default="")
    count: Mapped[int] = mapped_column(BigInteger, default=0)
    visits: Mapped[int] = mapped_column(BigInteger, default=0)


# Spec 0002: Cloudflare Web Analytics' daily numbers, kept for good (Cloudflare keeps ~184 days).
CF_TOTAL = "total"
CF_PAGES = "pages"
CF_COUNTRIES = "countries"
CF_SOURCES = "sources"
CF_DEVICES = "devices"
CF_LIST_KINDS = (CF_PAGES, CF_COUNTRIES, CF_SOURCES, CF_DEVICES)
CF_KINDS = (CF_TOTAL, *CF_LIST_KINDS)
CF_TOTAL_KEY = "*"
CF_KEY_MAX_LENGTH = 300
CF_ROWS_PER_KIND = 100


class CloudflareDailyStat(Entity):
    """One Cloudflare number of one day (spec 0002). Nothing identifies a visitor: Cloudflare only
    gives totals. `kind` "total" has key "*"; the list kinds keep a day's top CF_ROWS_PER_KIND
    pages, countries, referring hosts ("" = direct) or device types."""

    __tablename__ = "cloudflare_daily_stats"
    __table_args__ = (
        CheckConstraint(one_of("kind", CF_KINDS), name="kind_valid"),
        CheckConstraint("page_views >= 0 AND visits >= 0", name="counts_valid"),
        UniqueConstraint("day", "kind", "key", name="uq_cloudflare_daily_stats_row"),
    )

    day: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH))
    key: Mapped[str] = mapped_column(String(CF_KEY_MAX_LENGTH), default="")
    page_views: Mapped[int] = mapped_column(BigInteger, default=0)
    visits: Mapped[int] = mapped_column(BigInteger, default=0)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
