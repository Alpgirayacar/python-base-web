"""Public pages. Only published content is ever shown; a draft is "not found" like a missing page
(and a 404 of the site first looks for a redirect: app.main)."""

import math
import re
from typing import Annotated, Any
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from starlette.requests import Request
from starlette.responses import Response

from app.core.cookies import FORM_COOKIE
from app.core.errors import AppError, PermissionDeniedError, TooManyRequestsError
from app.core.http import toolkit
from app.core.pagination import PageRequest
from app.core.templating import client_ip
from app.service.articles import ArticleQuery
from app.service.catalog import PRODUCT_PATH_PREFIX, ProductQuery
from app.service.registry import ServiceRegistry
from app.service.site import ContactInput
from app.service.visitors import VisitorClassifier
from app.web.catalog import product_page
from app.web.deps import services, visitors

PER_PAGE = 10
HOME_COUNT = 3
HOME_PRODUCTS = 8
HOME_FEATURED = 4
HOME_ARTISTS = 6
SITEMAP_PAGES = 50
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")

Services = Annotated[ServiceRegistry, Depends(services)]
PageNumber = Annotated[int, Query(ge=1, le=10_000)]


def _paged(registry: ServiceRegistry, query: ArticleQuery, page: int) -> dict[str, Any]:
    result = registry.articles.search(
        query, PageRequest(PER_PAGE, (page - 1) * PER_PAGE), published_only=True
    )
    return {
        "articles": result.items,
        "page": page,
        "pages": max(1, math.ceil(result.total / PER_PAGE)),
        "total": result.total,
        "file_url": registry.files.url,
    }


def build_router(article_prefix: str) -> APIRouter:
    router = APIRouter()
    prefix = article_prefix.rstrip("/")

    @router.get("/healthz", include_in_schema=False)
    def health(registry: Services) -> JSONResponse:
        ok = registry.database_ok()
        return JSONResponse(
            {"status": "ok" if ok else "unavailable", "database": ok},
            status_code=200 if ok else 503,
            headers={"cache-control": "no-store"},
        )

    @router.get("/")
    def home(request: Request, registry: Services) -> Response:
        latest = registry.articles.search(
            ArticleQuery(), PageRequest(HOME_COUNT, 0), published_only=True
        )
        featured = product_page(registry, ProductQuery(featured_only=True), 1, HOME_FEATURED)
        newest = product_page(registry, ProductQuery(), 1, HOME_PRODUCTS)
        categories = registry.categories.list_all()
        return toolkit(request).renderer.render(
            request,
            "web/home.html",
            {
                "articles": latest.items,
                "file_url": registry.files.url,
                # Spec 0003: the shop window.
                "featured_products": featured["products"],
                "new_products": newest["products"],
                "top_categories": [c for c in categories if c.parent_id is None],
                "artists": registry.artists.with_published_works()[:HOME_ARTISTS],
            },
        )

    @router.get(prefix)
    def article_list(request: Request, registry: Services, page: PageNumber = 1) -> Response:
        context = _paged(registry, ArticleQuery(), page)
        return toolkit(request).renderer.render(request, "web/article_list.html", context)

    @router.get(prefix + "/{slug}")
    def article_page(
        request: Request,
        slug: str,
        registry: Services,
        classifier: Annotated[VisitorClassifier, Depends(visitors)],
    ) -> Response:
        article = registry.articles.get(slug, published_only=True)
        user_agent = request.headers.get("user-agent", "")
        views = article.view_count
        if not classifier.is_bot(user_agent):
            visitor = classifier.visitor_hash(
                registry.analytics.today(), client_ip(request), user_agent
            )
            _, views = registry.articles.count_view(slug, visitor)
        context = {
            "article": article,
            "views": views,
            "documents": registry.articles.documents(article),
            "file_url": registry.files.url,
        }
        return toolkit(request).renderer.render(request, "web/article.html", context)

    @router.get("/categories/{slug}")
    def category_page(
        request: Request, slug: str, registry: Services, page: PageNumber = 1
    ) -> Response:
        category = registry.categories.get(slug)
        context = _paged(registry, ArticleQuery(category=slug), page)
        context.update(heading=category.name, description=category.description)
        return toolkit(request).renderer.render(request, "web/article_list.html", context)

    @router.get("/tags/{slug}")
    def tag_page(request: Request, slug: str, registry: Services, page: PageNumber = 1) -> Response:
        tag = registry.tags.get(slug)
        context = _paged(registry, ArticleQuery(tag=slug), page)
        context.update(heading=tag.name)
        return toolkit(request).renderer.render(request, "web/article_list.html", context)

    @router.get("/search")
    def search_page(
        request: Request,
        registry: Services,
        q: Annotated[str, Query(max_length=100)] = "",
        page: PageNumber = 1,
    ) -> Response:
        context: dict[str, Any] = {
            "q": q.strip(),
            "articles": [],
            "products": [],
            "product_total": 0,
            "page": 1,
            "pages": 1,
        }
        if context["q"]:
            context.update(_paged(registry, ArticleQuery(search=context["q"]), page))
            # Spec 0003: the first page of matching products (name or SKU) is shown above.
            found = product_page(registry, ProductQuery(search=context["q"]), 1)
            context.update(
                products=found["products"],
                product_total=found["total"],
            )
        return toolkit(request).renderer.render(request, "web/search.html", context)

    @router.get("/contact")
    def contact_form(
        request: Request,
        registry: Services,
        sent: bool = False,
        product: Annotated[str, Query(max_length=200)] = "",
    ) -> Response:
        # Spec 0003: "Contact us about this product" opens the form with the product chosen.
        chosen = registry.products.find_published(product)
        values = {"subject": f"Inquiry: {chosen.name}"[:200]} if chosen else {}
        return _contact_page(
            request,
            {"sent": sent, "values": values, "product": chosen, "file_url": registry.files.url},
        )

    @router.post("/contact")
    async def contact_submit(request: Request, registry: Services) -> Response:
        kit = toolkit(request)
        form = await request.form()
        values = {
            name: str(form.get(name) or "").strip()
            for name in ("name", "email", "subject", "body", "product")
        }
        values["product"] = values["product"][:200]
        if not kit.csrf.check_form(
            kit.cookies.read(request, FORM_COOKIE), str(form.get(kit.csrf.FIELD) or "")
        ):
            raise PermissionDeniedError("csrf_failed")
        if not kit.form_limiter.hit(f"contact|{client_ip(request)}"):
            raise TooManyRequestsError("too_many_requests")
        if form.get("website"):
            # Honeypot: people never see the field, bots fill it. Look successful, store nothing.
            return RedirectResponse("/contact?sent=1", status_code=303)
        error = _contact_error(values)
        if error is None:
            data = ContactInput(
                name=values["name"],
                email=values["email"],
                subject=values["subject"],
                body=values["body"],
                captcha_token=str(form.get("cf-turnstile-response") or ""),
                product=values["product"],
            )
            try:
                registry.contact.submit(data, client_ip(request))
            except AppError as exc:
                error = exc.code
        if error is not None:
            chosen = registry.products.find_published(values["product"])
            return _contact_page(
                request,
                {
                    "error": error,
                    "values": values,
                    "product": chosen,
                    "file_url": registry.files.url,
                },
                status_code=422,
            )
        return RedirectResponse("/contact?sent=1", status_code=303)

    @router.get("/robots.txt", response_class=PlainTextResponse)
    def robots(registry: Services) -> str:
        base = registry.public_base_url
        return f"User-agent: *\nDisallow: /admin\nDisallow: /search\nSitemap: {base}/sitemap.xml\n"

    @router.get("/sitemap.xml")
    def sitemap(registry: Services) -> Response:
        base = registry.public_base_url
        urls = [f"{base}/", f"{base}{prefix}"]
        for number in range(SITEMAP_PAGES):
            page = registry.articles.search(
                ArticleQuery(), PageRequest(100, number * 100), published_only=True
            )
            urls += [f"{base}{prefix}/{article.slug}" for article in page.items]
            if (number + 1) * 100 >= page.total:
                break
        urls.append(f"{base}{PRODUCT_PATH_PREFIX}")
        for number in range(SITEMAP_PAGES):
            products = registry.products.search(
                ProductQuery(), PageRequest(100, number * 100), published_only=True
            )
            urls += [f"{base}{PRODUCT_PATH_PREFIX}/{product.slug}" for product in products.items]
            if (number + 1) * 100 >= products.total:
                break
        urls += [
            f"{base}/categories/{category.slug}" for category in registry.categories.list_all()
        ]
        urls.append(f"{base}/artists")
        urls += [f"{base}/artists/{a.slug}" for a in registry.artists.with_published_works()]
        body = "".join(f"<url><loc>{escape(url)}</loc></url>" for url in urls)
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'
        )
        return Response(xml, media_type="application/xml")

    return router


def _contact_error(values: dict[str, str]) -> str | None:
    if not values["name"] or len(values["name"]) > 200:
        return "name_required"
    if len(values["email"]) > 320 or not _EMAIL.fullmatch(values["email"]):
        return "email_invalid"
    if len(values["subject"]) > 200:
        return "subject_too_long"
    if not values["body"] or len(values["body"]) > 5000:
        return "message_required"
    return None


def _contact_page(request: Request, context: dict[str, Any], status_code: int = 200) -> Response:
    kit = toolkit(request)
    nonce = kit.cookies.read(request, FORM_COOKIE) or kit.csrf.new_nonce()
    context["csrf_token"] = kit.csrf.form_token(nonce)
    response = kit.renderer.render(
        request,
        "web/contact.html",
        context,
        status_code=status_code,
        headers={"cache-control": "no-store"},
    )
    kit.cookies.write(response, FORM_COOKIE, nonce)
    return response
