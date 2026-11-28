"""The product catalogue (spec 0003, docs/domain.md).

Rules:
  There is no cart and no payment: a product is shown, and visitors ask about it through the
  contact form ("Contact us about this product").
  The description is cleaned with the allow-list on every save; an empty summary is made from it.
  Spec 0004: there are no prices; a visitor enquires about a work.
  The SKU is optional and unique. The stock status is one of STOCK_STATES.
  Publishing sets the publication time if there is none. Only drafts may be deleted.
  Changing the slug of a published product writes a redirect from the old address (one hop).
  The cover is one image; the gallery is an ordered list of images. A replaced or removed image
  is released (its row and its bytes go).
  A category filter covers the category and every category below it.
  Spec 0004: a product may have one artist; the artist filter and the search use it.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.core.clock import Clock
from app.core.errors import ConflictError, NotFoundError, RuleViolationError
from app.core.pagination import Page, PageRequest
from app.models.base import STATUS_DRAFT, STATUS_PUBLISHED, STATUSES
from app.models.catalog import (
    SKU_MAX_LENGTH,
    STOCK_IN,
    STOCK_ON_REQUEST,
    STOCK_OUT,
    STOCK_STATES,
    Product,
)
from app.models.content import SUMMARY_MAX_LENGTH
from app.models.files import KIND_IMAGE, OWNER_PRODUCT, ROLE_GALLERY, FileAttachment
from app.repositories.catalog import ProductFilter, ProductSort
from app.repositories.unit_of_work import UnitOfWork
from app.service.files.service import AttachmentInput, FileService
from app.service.site import move_address
from app.service.text import HtmlSanitizer, SlugGenerator, summarize

# The codes under names the HTTP layers may import (they may not import app.models: FD-2).
PRODUCT_STATUSES = STATUSES
IN_STOCK = STOCK_IN
OUT_OF_STOCK = STOCK_OUT
ON_REQUEST = STOCK_ON_REQUEST
STOCK_STATUSES = STOCK_STATES
PRODUCT_SORTS: tuple[ProductSort, ...] = ("newest", "name", "name_desc")

PRODUCT_PATH_PREFIX = "/products"
AUTO_SUMMARY_LENGTH = 300
RELATED_COUNT = 4


@dataclass(frozen=True)
class ProductQuery:
    status: str | None = None
    category: str | None = None
    artist: str | None = None
    stock_status: str | None = None
    featured_only: bool = False
    search: str | None = None
    sort: ProductSort = "newest"


@dataclass(frozen=True)
class ProductInput:
    name: str
    description_html: str = ""
    slug: str | None = None
    sku: str | None = None
    summary: str = ""
    stock_status: str = STOCK_IN
    is_featured: bool = False
    seo_title: str = ""
    seo_description: str = ""
    status: str = STATUS_DRAFT
    published_at: datetime | None = None
    category: str | None = None
    artist: str | None = None
    cover_file_id: uuid.UUID | None = None
    gallery: list[AttachmentInput] = field(default_factory=list)


class ProductService:
    def __init__(
        self,
        uow: UnitOfWork,
        files: FileService,
        slugs: SlugGenerator,
        sanitizer: HtmlSanitizer,
        clock: Clock,
        product_path_prefix: str,
    ) -> None:
        self._uow = uow
        self._files = files
        self._slugs = slugs
        self._sanitizer = sanitizer
        self._clock = clock
        self._path_prefix = product_path_prefix.rstrip("/")
        self._replaced: list[int] = []

    @property
    def path_prefix(self) -> str:
        return self._path_prefix

    # --- reading ---------------------------------------------------------------

    def search(self, query: ProductQuery, page: PageRequest, published_only: bool) -> Page[Product]:
        category_ids: list[int] = []
        if query.category:
            category = self._uow.categories.by_slug(query.category)
            if category is None:
                return Page([], 0, page.limit, page.offset)
            category_ids = self._uow.categories.subtree_ids(category.id)
        artist_id = None
        if query.artist:
            artist = self._uow.artists.by_slug(query.artist)
            if artist is None:
                return Page([], 0, page.limit, page.offset)
            artist_id = artist.id
        criteria = ProductFilter(
            status=query.status if query.status in STATUSES else None,
            published_only=published_only,
            category_ids=tuple(category_ids),
            artist_id=artist_id,
            stock_status=query.stock_status if query.stock_status in STOCK_STATES else None,
            featured_only=query.featured_only,
            search=(query.search or "").strip()[:100] or None,
            sort=query.sort,
        )
        return self._uow.products.search(criteria, page)

    def get(self, slug: str, published_only: bool) -> Product:
        product = self._uow.products.by_slug(slug)
        if product is None or (published_only and not product.is_published):
            raise NotFoundError("product", slug)
        return product

    def find_published(self, slug: str) -> Product | None:
        """The published product with this slug, or None (no error: the contact form)."""
        product = self._uow.products.by_slug(slug) if slug else None
        return product if product is not None and product.is_published else None

    def gallery(self, product: Product) -> list[FileAttachment]:
        return self._files.attachments(OWNER_PRODUCT, product.id, ROLE_GALLERY)

    def related(self, product: Product, count: int = RELATED_COUNT) -> list[Product]:
        """Other published products of the same category (newest first); none without one."""
        if product.category_id is None:
            return []
        criteria = ProductFilter(
            published_only=True, category_ids=(product.category_id,), exclude_id=product.id
        )
        return self._uow.products.search(criteria, PageRequest(count, 0)).items

    # --- writing ---------------------------------------------------------------

    def create(self, data: ProductInput) -> Product:
        product = Product(name=data.name.strip())
        product.slug = self._slug_for(data.slug, product.name, None)
        self._uow.products.add(product)
        self._apply(product, vars(data))
        return self._save(product)

    def update(self, slug: str, changes: dict[str, Any]) -> Product:
        product = self.get(slug, published_only=False)
        old_slug = product.slug
        if changes.get("name") is not None:
            product.name = str(changes["name"]).strip()
        if changes.get("slug") is not None and changes["slug"] != old_slug:
            product.slug = self._slug_for(changes["slug"], product.name, product.id)
            if product.is_published:
                move_address(
                    self._uow,
                    f"{self._path_prefix}/{old_slug}",
                    f"{self._path_prefix}/{product.slug}",
                )
        self._apply(product, changes)
        return self._save(product)

    def delete(self, slug: str) -> None:
        product = self.get(slug, published_only=False)
        if product.is_published:
            raise RuleViolationError("product_published", "unpublish the product first")
        cover = product.cover_file_id
        self._files.remove_owner(OWNER_PRODUCT, product.id)
        self._uow.products.delete(product)
        self._files.release(cover)
        self._uow.commit()
        self._files.flush_deletions()

    # --- helpers -----------------------------------------------------------------

    def _apply(self, product: Product, data: dict[str, Any]) -> None:
        """Copy the given fields onto the product; keys not in `data` stay as they are."""
        for name in ("seo_title", "seo_description"):
            if data.get(name) is not None:
                setattr(product, name, str(data[name]).strip())
        if "sku" in data:
            product.sku = self._sku_for(data["sku"], product.id)
        if data.get("description_html") is not None:
            product.description_html = self._sanitizer.clean(data["description_html"])
        if data.get("summary") is not None:
            product.summary = str(data["summary"]).strip()[:SUMMARY_MAX_LENGTH]
        if not product.summary:
            product.summary = summarize(product.description_html, AUTO_SUMMARY_LENGTH)
        if data.get("stock_status") is not None:
            if data["stock_status"] not in STOCK_STATES:
                raise RuleViolationError("stock_status_invalid")
            product.stock_status = data["stock_status"]
        if data.get("is_featured") is not None:
            product.is_featured = bool(data["is_featured"])
        if "published_at" in data and data["published_at"] is not None:
            product.published_at = data["published_at"]
        if data.get("status") is not None:
            self._set_status(product, data["status"])
        if "category" in data:
            product.category = self._category(data["category"]) if data["category"] else None
        if "artist" in data:
            product.artist = self._artist(data["artist"]) if data["artist"] else None
        self._uow.session.flush()
        if "cover_file_id" in data:
            product.cover_file_id = self._swap(product.cover_file_id, data["cover_file_id"])
        if data.get("gallery") is not None:
            items = [
                g if isinstance(g, AttachmentInput) else AttachmentInput(**g)
                for g in data["gallery"]
            ]
            self._files.set_attachments(OWNER_PRODUCT, product.id, ROLE_GALLERY, KIND_IMAGE, items)

    def _swap(self, current: int | None, wanted: uuid.UUID | None) -> int | None:
        new = self._files.get_of_kind(wanted, KIND_IMAGE)
        new_id = new.id if new else None
        if current is not None and current != new_id:
            self._replaced.append(current)
        return new_id

    def _save(self, product: Product) -> Product:
        if not product.name:
            raise RuleViolationError("name_required")
        self._uow.session.flush()
        replaced, self._replaced = self._replaced, []
        for file_id in replaced:
            self._files.release(file_id)
        self._uow.commit()
        self._files.flush_deletions()
        return product

    def _set_status(self, product: Product, status: str) -> None:
        if status not in STATUSES:
            raise RuleViolationError("status_invalid")
        product.status = status
        if status == STATUS_PUBLISHED and product.published_at is None:
            product.published_at = self._clock.now()

    def _category(self, slug: str) -> Any:
        found = self._uow.categories.by_slug(slug)
        if found is None:
            raise RuleViolationError("category_unknown", f"category '{slug}' does not exist")
        return found

    def _artist(self, slug: str) -> Any:
        found = self._uow.artists.by_slug(slug)
        if found is None:
            raise RuleViolationError("artist_unknown", f"artist '{slug}' does not exist")
        return found

    def _sku_for(self, wanted: object, product_id: int | None) -> str | None:
        sku = str(wanted).strip() if wanted is not None else ""
        if not sku:
            return None
        if len(sku) > SKU_MAX_LENGTH:
            raise RuleViolationError("sku_invalid")
        if self._uow.products.sku_taken(sku, product_id):
            raise ConflictError("sku_taken", f"SKU '{sku}' is taken")
        return sku

    def _slug_for(self, wanted: str | None, name: str, product_id: int | None) -> str:
        repository = self._uow.products
        if wanted:
            if not self._slugs.is_valid(wanted):
                raise RuleViolationError("slug_invalid")
            if repository.slug_taken(wanted, product_id):
                raise ConflictError("slug_taken", f"slug '{wanted}' is taken")
            return wanted
        return self._slugs.unique(name, lambda s: repository.slug_taken(s, product_id), "product")
