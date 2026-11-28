"""The product catalogue (spec 0003): products shown like a shop, without a cart or payment.

Spec 0004: a product (an artwork) may have one artist. Artists are kept like authors: name, slug,
title (e.g. "Painter"), biography and a photo.

A product belongs to at most one category (the same tree articles use). Spec 0004: no prices are
kept or shown anywhere; visitors enquire. The description is HTML the service has cleaned with
the allow-list. The cover is one image (a foreign key); the gallery is an ordered list of images
in `file_attachments` (owner type "product", role "gallery").
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    CODE_MAX_LENGTH,
    NAME_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    Entity,
    PublishableMixin,
    SlugMixin,
    TimestampMixin,
    not_blank,
    one_of,
    publishable_checks,
    slug_format,
)
from app.models.content import (
    SEO_DESCRIPTION_MAX_LENGTH,
    SEO_TITLE_MAX_LENGTH,
    SUMMARY_MAX_LENGTH,
    Category,
)
from app.models.files import StoredFile

SKU_MAX_LENGTH = 64

STOCK_IN = "in_stock"
STOCK_OUT = "out_of_stock"
STOCK_ON_REQUEST = "on_request"
STOCK_STATES = (STOCK_IN, STOCK_OUT, STOCK_ON_REQUEST)


class Artist(SlugMixin, TimestampMixin, Entity):
    __tablename__ = "artists"
    __table_args__ = (
        CheckConstraint(not_blank("name"), name="name_not_blank"),
        CheckConstraint(slug_format(), name="slug_format"),
    )

    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH))
    title: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), default="")
    bio: Mapped[str] = mapped_column(Text, default="")
    # Named like the author's photo so the shared admin pages handle both the same way.
    avatar_file_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("stored_files.id", ondelete="SET NULL")
    )

    avatar: Mapped[StoredFile | None] = relationship(lazy="joined")


class Product(SlugMixin, PublishableMixin, TimestampMixin, Entity):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(not_blank("name"), name="name_not_blank"),
        CheckConstraint(slug_format(), name="slug_format"),
        CheckConstraint(publishable_checks()[0], name="status_valid"),
        CheckConstraint(publishable_checks()[1], name="published_has_date"),
        CheckConstraint(one_of("stock_status", STOCK_STATES), name="stock_status_valid"),
        CheckConstraint("sku IS NULL OR " + not_blank("sku"), name="sku_not_blank"),
        Index("ix_products_status_published_at", "status", "published_at"),
    )

    name: Mapped[str] = mapped_column(String(TITLE_MAX_LENGTH))
    # Optional stock-keeping code; unique when given (NULLs never clash).
    sku: Mapped[str | None] = mapped_column(String(SKU_MAX_LENGTH), unique=True)
    summary: Mapped[str] = mapped_column(String(SUMMARY_MAX_LENGTH), default="")
    description_html: Mapped[str] = mapped_column(Text, default="")
    stock_status: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH), default=STOCK_IN)
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    seo_title: Mapped[str] = mapped_column(String(SEO_TITLE_MAX_LENGTH), default="")
    seo_description: Mapped[str] = mapped_column(String(SEO_DESCRIPTION_MAX_LENGTH), default="")
    category_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    cover_file_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("stored_files.id", ondelete="SET NULL")
    )
    # Spec 0004: who made it. An artist with works cannot be deleted (service + RESTRICT).
    artist_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("artists.id", ondelete="RESTRICT"), index=True
    )

    category: Mapped[Category | None] = relationship(lazy="joined")
    artist: Mapped[Artist | None] = relationship(lazy="joined")
    cover: Mapped[StoredFile | None] = relationship(lazy="joined")
