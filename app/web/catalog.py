"""The public product catalogue (spec 0003): list with filters and sorting, product page.

No cart and no payment: the product page links to the contact form with the product chosen
(/contact?product=<slug>). Only published products are ever shown; a draft is "not found".
The templates are placeholders; every value a design needs is in the context.
"""

import math
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from starlette.requests import Request
from starlette.responses import Response

from app.core.http import toolkit
from app.core.pagination import PageRequest
from app.service.catalog import (
    PRODUCT_PATH_PREFIX,
    PRODUCT_SORTS,
    STOCK_STATUSES,
    ProductQuery,
)
from app.service.registry import ServiceRegistry
from app.web.deps import services

PER_PAGE = 24

Services = Annotated[ServiceRegistry, Depends(services)]
PageNumber = Annotated[int, Query(ge=1, le=10_000)]


def product_page(
    registry: ServiceRegistry, query: ProductQuery, page: int, per_page: int = PER_PAGE
) -> dict[str, Any]:
    """A page of published products and what a list template needs to show it."""
    result = registry.products.search(
        query, PageRequest(per_page, (page - 1) * per_page), published_only=True
    )
    return {
        "products": result.items,
        "total": result.total,
        "page": page,
        "pages": max(1, math.ceil(result.total / per_page)),
        "currency": registry.products.currency(),
        "file_url": registry.files.url,
    }


def build_router() -> APIRouter:
    router = APIRouter()
    prefix = PRODUCT_PATH_PREFIX

    @router.get(prefix)
    def product_list(
        request: Request,
        registry: Services,
        page: PageNumber = 1,
        category: Annotated[str, Query(max_length=200)] = "",
        stock: Annotated[str, Query(max_length=30)] = "",
        sort: Annotated[str, Query(max_length=30)] = "",
    ) -> Response:
        chosen_sort = sort if sort in PRODUCT_SORTS else PRODUCT_SORTS[0]
        chosen_stock = stock if stock in STOCK_STATUSES else ""
        chosen_category = registry.categories.get(category) if category else None
        query = ProductQuery(
            category=chosen_category.slug if chosen_category else None,
            stock_status=chosen_stock or None,
            sort=chosen_sort,
        )
        context = product_page(registry, query, page)
        context.update(
            category=chosen_category,
            categories=registry.categories.list_all(),
            stock=chosen_stock,
            stock_statuses=STOCK_STATUSES,
            sort=chosen_sort,
            sorts=PRODUCT_SORTS,
        )
        return toolkit(request).renderer.render(request, "web/product_list.html", context)

    @router.get(prefix + "/{slug}")
    def product_detail(request: Request, slug: str, registry: Services) -> Response:
        product = registry.products.get(slug, published_only=True)
        context = {
            "product": product,
            "gallery": registry.products.gallery(product),
            "related": registry.products.related(product),
            "currency": registry.products.currency(),
            "file_url": registry.files.url,
            "contact_url": f"/contact?product={product.slug}",
        }
        return toolkit(request).renderer.render(request, "web/product.html", context)

    return router
