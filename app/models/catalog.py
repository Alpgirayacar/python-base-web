"""The product catalogue (spec 0003): products shown like a shop, without a cart or payment.

A product belongs to at most one category (the same tree articles use). Its price is optional: a
product without one is "price on request". The description is HTML the service has cleaned with
the allow-list. The cover is one image (a foreign key); the gallery is an ordered list of images
in `file_attachments` (owner type "product", role "gallery").
"""

from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    CODE_MAX_LENGTH,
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
PRICE_PRECISION = 12
PRICE_SCALE = 2
MAX_PRICE = Decimal("9999999999.99")

STOCK_IN = "in_stock"
STOCK_OUT = "out_of_stock"
STOCK_ON_REQUEST = "on_request"
STOCK_STATES = (STOCK_IN, STOCK_OUT, STOCK_ON_REQUEST)


class Product(SlugMixin, PublishableMixin, TimestampMixin, Entity):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(not_blank("name"), name="name_not_blank"),
        CheckConstraint(slug_format(), name="slug_format"),
        CheckConstraint(publishable_checks()[0], name="status_valid"),
        CheckConstraint(publishable_checks()[1], name="published_has_date"),
        CheckConstraint(one_of("stock_status", STOCK_STATES), name="stock_status_valid"),
        CheckConstraint("price IS NULL OR price >= 0", name="price_not_negative"),
        CheckConstraint("sku IS NULL OR " + not_blank("sku"), name="sku_not_blank"),
        Index("ix_products_status_published_at", "status", "published_at"),
    )

    name: Mapped[str] = mapped_column(String(TITLE_MAX_LENGTH))
    # Optional stock-keeping code; unique when given (NULLs never clash).
    sku: Mapped[str | None] = mapped_column(String(SKU_MAX_LENGTH), unique=True)
    summary: Mapped[str] = mapped_column(String(SUMMARY_MAX_LENGTH), default="")
    description_html: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[Decimal | None] = mapped_column(Numeric(PRICE_PRECISION, PRICE_SCALE))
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

    category: Mapped[Category | None] = relationship(lazy="joined")
    cover: Mapped[StoredFile | None] = relationship(lazy="joined")

    @property
    def has_price(self) -> bool:
        return self.price is not None
