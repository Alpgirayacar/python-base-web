"""Declarative base, naming convention, reusable column mixins and CHECK-rule builders.

Business rules that can live in the database are enforced as constraints, so a bug in the service
layer cannot break them (docs/domain.md). Every entity derives from `Entity`; mixins add the
columns a kind of entity shares (timestamps, slug, publication state).
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Identity, MetaData, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

# Deterministic constraint names: migrations can drop exactly what they created, on every machine.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Lower-case ASCII words separated by single hyphens. In Python use re.fullmatch.
SLUG_PATTERN = "^[a-z0-9]+(-[a-z0-9]+)*$"

NAME_MAX_LENGTH = 200
SLUG_MAX_LENGTH = 200
TITLE_MAX_LENGTH = 300
EMAIL_MAX_LENGTH = 320
PATH_MAX_LENGTH = 500
STORAGE_KEY_MAX_LENGTH = 500
CODE_MAX_LENGTH = 30


def one_of(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({listed})"


def not_blank(column: str) -> str:
    """Rejects "", spaces, tabs, line breaks and no-break spaces alone."""
    return f"{column} !~ '^[[:space:]\\u00a0]*$'"


def slug_format(column: str = "slug") -> str:
    return f"{column} ~ '{SLUG_PATTERN}'"


def site_path(column: str) -> str:
    """A path on this site: starts with "/", not with "//" or "/\\", no control characters.

    Browsers read "//" and "/\\" as another host and drop tab/CR/LF before parsing, so a stored
    redirect can never become an open redirect.
    """
    return (
        f"left({column}, 1) = '/' AND left({column}, 2) NOT IN ('//', '/' || chr(92))"
        f" AND {column} !~ '[[:cntrl:]]'"
    )


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Entity(Base):
    """Abstract root of every table with a surrogate key: bigint identity."""

    __abstract__ = True

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True, sort_order=-10)


class TimestampMixin:
    """created_at fills on insert; updated_at also moves forward on every ORM update."""

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SlugMixin:
    """A unique, URL-safe identifier; the public key of the row (never the numeric id)."""

    @declared_attr
    def slug(cls) -> Mapped[str]:  # noqa: N805
        return mapped_column(String(SLUG_MAX_LENGTH), unique=True)


STATUS_DRAFT = "draft"
STATUS_PUBLISHED = "published"
STATUSES = (STATUS_DRAFT, STATUS_PUBLISHED)


class PublishableMixin:
    """Draft or published; a published row has a publication time (checked by the table)."""

    @declared_attr
    def status(cls) -> Mapped[str]:  # noqa: N805
        return mapped_column(String(CODE_MAX_LENGTH), default=STATUS_DRAFT)

    @declared_attr
    def published_at(cls) -> Mapped[datetime | None]:  # noqa: N805
        return mapped_column(DateTime(timezone=True))

    @property
    def is_published(self) -> bool:
        return self.status == STATUS_PUBLISHED


def publishable_checks() -> tuple[str, str]:
    """The two CHECK rules every publishable table carries."""
    return (
        one_of("status", STATUSES),
        f"status <> '{STATUS_PUBLISHED}' OR published_at IS NOT NULL",
    )
