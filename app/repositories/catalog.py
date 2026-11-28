"""Products (spec 0003): look-up, filtered and sorted lists."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import Select, exists, or_, select

from app.core.pagination import Page, PageRequest
from app.models.base import STATUS_PUBLISHED
from app.models.catalog import Product
from app.repositories.base import SqlRepository, like_pattern

ProductSort = Literal["newest", "created", "price_asc", "price_desc", "name"]
_PRODUCT_ORDER: dict[str, tuple[Any, ...]] = {
    "newest": (Product.published_at.desc().nulls_last(),),
    "created": (Product.created_at.desc(),),
    # A product without a price ("on request") comes after every priced one, both ways.
    "price_asc": (Product.price.asc().nulls_last(),),
    "price_desc": (Product.price.desc().nulls_last(),),
    "name": (Product.name.asc(),),
}


@dataclass(frozen=True)
class ProductFilter:
    status: str | None = None
    published_only: bool = False
    # Any of these categories (the service expands a category to its subtree).
    category_ids: Sequence[int] = field(default_factory=tuple)
    stock_status: str | None = None
    featured_only: bool = False
    search: str | None = None
    exclude_id: int | None = None
    sort: ProductSort = "newest"


class ProductRepository(SqlRepository[Product]):
    model = Product

    def by_slug(self, slug: str) -> Product | None:
        return self.get_by(slug=slug)

    def slug_taken(self, slug: str, except_id: int | None = None) -> bool:
        query = select(Product.id).where(Product.slug == slug)
        if except_id is not None:
            query = query.where(Product.id != except_id)
        return self.session.scalar(query) is not None

    def sku_taken(self, sku: str, except_id: int | None = None) -> bool:
        query = select(Product.id).where(Product.sku == sku)
        if except_id is not None:
            query = query.where(Product.id != except_id)
        return self.session.scalar(query) is not None

    def uses_category(self, category_id: int) -> bool:
        return bool(self.session.scalar(select(exists().where(Product.category_id == category_id))))

    def search(self, criteria: ProductFilter, page: PageRequest) -> Page[Product]:
        return self.paginate(self._query(criteria), page)

    def _query(self, criteria: ProductFilter) -> Select[Any]:
        query = select(Product)
        if criteria.published_only:
            query = query.where(Product.status == STATUS_PUBLISHED)
        elif criteria.status is not None:
            query = query.where(Product.status == criteria.status)
        if criteria.category_ids:
            query = query.where(Product.category_id.in_(list(criteria.category_ids)))
        if criteria.stock_status is not None:
            query = query.where(Product.stock_status == criteria.stock_status)
        if criteria.featured_only:
            query = query.where(Product.is_featured.is_(True))
        if criteria.exclude_id is not None:
            query = query.where(Product.id != criteria.exclude_id)
        if criteria.search:
            pattern = like_pattern(criteria.search)
            query = query.where(
                or_(
                    Product.name.ilike(pattern, escape="\\"),
                    Product.sku.ilike(pattern, escape="\\"),
                )
            )
        return query.order_by(*_PRODUCT_ORDER[criteria.sort], Product.id.desc())
