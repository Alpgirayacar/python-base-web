"""The product editor (spec 0003): list, create, edit, delete.

Fields: name, slug, SKU, summary, description (HTML, cleaned by ProductService), price (optional:
blank = "price on request"), stock status, featured, status, category, SEO fields, a cover image
and an ordered gallery of images. As in the article editor, uploads are stored first, then the
product is saved with their ids; if the save fails, the new uploads are discarded again.
"""

import math
import uuid
from dataclasses import dataclass, field, replace
from typing import Annotated, Any

from fastapi import APIRouter, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import Response

from app.admin.deps import CurrentCaller, Services, render
from app.admin.forms import Upload, checked, number, read_upload, read_uploads, text, texts, uuids
from app.admin.routes.articles import category_options
from app.core.errors import AppError, RuleViolationError
from app.core.pagination import PageRequest
from app.service.auth import Caller
from app.service.catalog import (
    IN_STOCK,
    PRODUCT_STATUSES,
    STOCK_STATUSES,
    ProductInput,
    ProductQuery,
    parse_price,
)
from app.service.files.service import IMAGE, AttachmentInput
from app.service.registry import ServiceRegistry

PER_PAGE = 20
MAX_DESCRIPTION = 200_000
NEW_GALLERY_SLOTS = 6
DRAFT = PRODUCT_STATUSES[0]

router = APIRouter()


@dataclass
class GalleryRow:
    id: str
    title: str = ""
    url: str | None = None
    position: int = 0


@dataclass
class ProductForm:
    """What the editor shows: from the product, or from a submitted form that failed."""

    name: str = ""
    slug: str = ""
    sku: str = ""
    summary: str = ""
    description_html: str = ""
    price: str = ""
    stock_status: str = IN_STOCK
    is_featured: bool = False
    status: str = DRAFT
    category: str = ""
    seo_title: str = ""
    seo_description: str = ""
    cover_url: str | None = None
    gallery: list[GalleryRow] = field(default_factory=list)
    cover_remove: bool = False
    removed_gallery: list[str] = field(default_factory=list)

    @classmethod
    def from_product(cls, product: Any, registry: ServiceRegistry) -> ProductForm:
        files = registry.files
        return cls(
            name=product.name,
            slug=product.slug,
            sku=product.sku or "",
            summary=product.summary,
            description_html=product.description_html,
            price=f"{product.price:.2f}" if product.price is not None else "",
            stock_status=product.stock_status,
            is_featured=product.is_featured,
            status=product.status,
            category=product.category.slug if product.category else "",
            seo_title=product.seo_title,
            seo_description=product.seo_description,
            cover_url=files.url(product.cover),
            gallery=[
                GalleryRow(
                    id=str(link.file.public_id),
                    title=link.title,
                    url=files.url(link.file),
                    position=index + 1,
                )
                for index, link in enumerate(registry.products.gallery(product))
            ],
        )

    @classmethod
    def from_form(cls, form: FormData) -> ProductForm:
        ids, titles = texts(form, "gallery_id", 60), texts(form, "gallery_title", 150)
        positions = [number(form, f"gallery_order:{i}", 0) for i in ids]
        return cls(
            name=text(form, "name", 300),
            slug=text(form, "slug", 200),
            sku=text(form, "sku", 64),
            summary=text(form, "summary", 500),
            description_html=_raw(form, "description_html", MAX_DESCRIPTION),
            price=text(form, "price", 30),
            stock_status=text(form, "stock_status", 30) or IN_STOCK,
            is_featured=checked(form, "is_featured"),
            status=text(form, "status", 30) or DRAFT,
            category=text(form, "category", 200),
            seo_title=text(form, "seo_title", 70),
            seo_description=text(form, "seo_description", 160),
            gallery=[
                GalleryRow(id=i, title=t, position=p)
                for i, t, p in zip(ids, titles, positions, strict=False)
            ],
            cover_remove=checked(form, "cover_remove"),
            removed_gallery=texts(form, "gallery_remove", 60),
        )


def _raw(form: FormData, name: str, limit: int) -> str:
    value = form.get(name)
    return value[:limit] if isinstance(value, str) else ""


@dataclass
class NewImages:
    cover: Upload | None
    gallery: list[tuple[Upload, str]]


# --- routes -----------------------------------------------------------------------------------


@router.get("/admin/products")
def product_list(
    request: Request,
    registry: Services,
    caller: CurrentCaller,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    status: Annotated[str, Query(max_length=30)] = "",
    category: Annotated[str, Query(max_length=200)] = "",
    q: Annotated[str, Query(max_length=100)] = "",
) -> Response:
    query = ProductQuery(
        status=status if status in PRODUCT_STATUSES else None,
        category=category or None,
        search=q or None,
        sort="created",
    )
    result = registry.products.search(
        query, PageRequest(PER_PAGE, (page - 1) * PER_PAGE), published_only=False
    )
    context = {
        "result": result,
        "page": page,
        "pages": max(1, math.ceil(result.total / PER_PAGE)),
        "status": status,
        "category": category,
        "q": q,
        "statuses": PRODUCT_STATUSES,
        "categories": category_options(registry),
        "currency": registry.products.currency(),
        "file_url": registry.files.url,
    }
    return render(request, caller, "admin/products/list.html", context)


@router.get("/admin/products/new")
def new_product(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    return _editor(request, registry, caller, ProductForm(), None)


@router.post("/admin/products")
async def create_product(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    return await _save(request, registry, caller, None)


@router.get("/admin/products/{slug}/edit")
def edit_product(
    request: Request, slug: str, registry: Services, caller: CurrentCaller
) -> Response:
    product = registry.products.get(slug, published_only=False)
    return _editor(request, registry, caller, ProductForm.from_product(product, registry), slug)


@router.post("/admin/products/{slug}")
async def update_product(
    request: Request, slug: str, registry: Services, caller: CurrentCaller
) -> Response:
    return await _save(request, registry, caller, slug)


@router.post("/admin/products/{slug}/delete")
def delete_product(
    request: Request, slug: str, registry: Services, caller: CurrentCaller
) -> Response:
    try:
        registry.products.delete(slug)
    except AppError as exc:
        return RedirectResponse(f"/admin/products/{slug}/edit?error={exc.code}", status_code=303)
    return RedirectResponse("/admin/products?notice=deleted", status_code=303)


# --- helpers ----------------------------------------------------------------------------------


def _editor(
    request: Request,
    registry: ServiceRegistry,
    caller: Caller,
    values: ProductForm,
    slug: str | None,
    error: str = "",
    status_code: int = 200,
) -> Response:
    context: dict[str, Any] = {
        "values": values,
        "slug": slug,
        "statuses": PRODUCT_STATUSES,
        "stock_statuses": STOCK_STATUSES,
        "categories": category_options(registry),
        "currency": registry.products.currency(),
        "new_slots": NEW_GALLERY_SLOTS,
        "limits": {IMAGE: registry.files.max_bytes(IMAGE) // (1024 * 1024)},
    }
    if error:
        context["error"] = error
    return render(request, caller, "admin/products/form.html", context, status_code=status_code)


async def _new_images(form: FormData, registry: ServiceRegistry) -> NewImages:
    limit = registry.files.max_bytes(IMAGE)
    cover = await read_upload(form.get("cover_file"), limit)
    uploads = await read_uploads(form.getlist("new_gallery_file"), limit)
    titles = texts(form, "new_gallery_title", 150)
    gallery = [
        (upload, titles[index] if index < len(titles) else "")
        for index, upload in enumerate(uploads)
        if upload is not None
    ]
    return NewImages(cover, gallery)


async def _save(
    request: Request, registry: ServiceRegistry, caller: Caller, slug: str | None
) -> Response:
    form = await request.form()
    values = ProductForm.from_form(form)
    try:
        images = await _new_images(form, registry)
    except AppError as exc:
        return await run_in_threadpool(_failed, request, registry, caller, values, slug, exc.code)
    result = await run_in_threadpool(_store, registry, caller, values, images, slug)
    if isinstance(result, AppError):
        return await run_in_threadpool(
            _failed, request, registry, caller, values, slug, result.code
        )
    return RedirectResponse(f"/admin/products/{result}/edit?notice=saved", status_code=303)


def _kept_gallery(values: ProductForm) -> list[AttachmentInput]:
    """The stored gallery images that stay, in the order given (blank or 0 = keep in place)."""
    removed = set(values.removed_gallery)
    kept = [
        (row.position if row.position > 0 else index + 1, index, row)
        for index, row in enumerate(values.gallery)
        if row.id not in removed
    ]
    return [
        AttachmentInput(file_id=file_id, title=row.title)
        for _, _, row in sorted(kept, key=lambda item: (item[0], item[1]))
        for file_id in uuids([row.id])
    ]


def _store(
    registry: ServiceRegistry,
    caller: Caller,
    values: ProductForm,
    images: NewImages,
    slug: str | None,
) -> str | AppError:
    """Upload, then save. Returns the product's slug, or the error after undoing the uploads."""
    if not values.name:
        return RuleViolationError("name_required")
    try:
        price = parse_price(values.price)
    except AppError as exc:
        return exc
    files = registry.files
    uploaded: list[uuid.UUID] = []
    email = caller.email or ""
    try:
        cover_id = None
        if images.cover is not None:
            cover = files.upload(IMAGE, images.cover.data, images.cover.name, email)
            uploaded.append(cover.public_id)
            cover_id = cover.public_id
        gallery = _kept_gallery(values)
        for upload, title in images.gallery:
            stored = files.upload(IMAGE, upload.data, upload.name, email)
            uploaded.append(stored.public_id)
            gallery.append(AttachmentInput(file_id=stored.public_id, title=title))
        changes: dict[str, Any] = {
            "name": values.name,
            "sku": values.sku or None,
            "summary": values.summary,
            "description_html": values.description_html,
            "price": price,
            "stock_status": values.stock_status,
            "is_featured": values.is_featured,
            "status": values.status,
            "category": values.category or None,
            "seo_title": values.seo_title,
            "seo_description": values.seo_description,
            "gallery": gallery,
        }
        if cover_id is not None or values.cover_remove:
            changes["cover_file_id"] = cover_id
        if slug is None:
            product = registry.products.create(
                ProductInput(
                    slug=values.slug or None,
                    cover_file_id=cover_id,
                    **{k: v for k, v in changes.items() if k != "cover_file_id"},
                )
            )
        else:
            if values.slug:
                changes["slug"] = values.slug
            product = registry.products.update(slug, changes)
        return str(product.slug)
    except AppError as exc:
        files.discard(uploaded)
        return exc


def _failed(
    request: Request,
    registry: ServiceRegistry,
    caller: Caller,
    values: ProductForm,
    slug: str | None,
    code: str,
) -> Response:
    """Show the form again with what was typed; the images shown are the stored ones."""
    if slug is not None:
        stored = ProductForm.from_product(
            registry.products.get(slug, published_only=False), registry
        )
        typed = {row.id: row for row in values.gallery}
        values = replace(
            values,
            cover_url=stored.cover_url,
            gallery=[
                replace(
                    row,
                    title=typed[row.id].title if row.id in typed else row.title,
                    position=typed[row.id].position if row.id in typed else row.position,
                )
                for row in stored.gallery
            ],
        )
    else:
        values = replace(values, gallery=[])
    return _editor(request, registry, caller, values, slug, error=code, status_code=422)
