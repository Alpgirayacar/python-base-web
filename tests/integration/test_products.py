"""Spec 0003: the product catalogue end to end (panel, public pages, contact form)."""

import re

import pytest
from sqlalchemy import Engine, text

from tests.integration.conftest import Browser, Site
from tests.support import MEDIA_BASE, jpeg, png

pytestmark = pytest.mark.integration
_GALLERY_ID = re.compile(r'name="gallery_id" value="([^"]+)"')


def _categories(admin: Browser) -> None:
    admin.page("/admin/categories")
    assert admin.post("/admin/categories", {"name": "Lamps"}).status_code == 303
    assert (
        admin.post("/admin/categories", {"name": "Desk Lamps", "parent": "lamps"}).status_code
        == 303
    )


def _product(admin: Browser, path: str = "/admin/products", **fields: object):  # type: ignore[no-untyped-def]
    data: dict[str, object] = {
        "name": "Brass Lamp",
        "sku": "LMP-001",
        "summary": "",
        "description_html": "<p>Warm light <script>alert(1)</script>for reading.</p>",
        "price": "1.250,50",
        "stock_status": "in_stock",
        "is_featured": "1",
        "status": "published",
        "category": "desk-lamps",
        "new_gallery_title": ["Side view", "Top view"],
    }
    data.update(fields)
    files = [
        ("cover_file", ("cover.jpg", jpeg())),
        ("new_gallery_file", ("side.png", png(300, 300))),
        ("new_gallery_file", ("top.png", png(320, 320))),
    ]
    return admin.post(path, data, files=files)


def _images(site: Site) -> set[str]:
    return {key for key in site.storage.objects if key.startswith("image/")}


def test_product_with_cover_and_gallery_is_published(site: Site, engine: Engine) -> None:
    """CB-1, CB-2, CB-3."""
    admin = site.superadmin()
    _categories(admin)
    admin.page("/admin/products/new")
    created = _product(admin)
    assert created.status_code == 303, created.text
    assert created.headers["location"] == "/admin/products/brass-lamp/edit?notice=saved"
    assert len(_images(site)) == 3
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT price, sku, stock_status, is_featured, summary FROM products")
        ).one()
    assert str(row.price) == "1250.50" and row.sku == "LMP-001"
    assert row.stock_status == "in_stock" and row.is_featured is True
    assert row.summary == "Warm light for reading."  # made from the cleaned description

    listing = admin.page("/admin/products")
    assert "Brass Lamp" in listing and "LMP-001" in listing and "1250.50 USD" in listing

    visitor = site.browser()
    page = visitor.get("/products/brass-lamp")
    assert page.status_code == 200
    html = page.text
    assert "<h1>Brass Lamp</h1>" in html
    assert "<script>alert" not in html  # cleaned by HtmlSanitizer
    assert "1250.50 USD" in html and "In stock" in html and "SKU: LMP-001" in html
    assert html.count(f'src="{MEDIA_BASE}/image/') == 3  # cover + two gallery images
    assert html.index('alt="Side view"') < html.index('alt="Top view"')
    assert 'href="/contact?product=brass-lamp"' in html
    assert 'data-track="product-contact"' in html

    assert "brass-lamp" in visitor.get("/products").text
    # A category filter covers the categories below it.
    assert "brass-lamp" in visitor.get("/products?category=lamps").text
    assert visitor.get("/products?category=missing").status_code == 404
    assert "brass-lamp" in visitor.get("/").text  # featured on the home page
    assert "Brass Lamp" in visitor.get("/search?q=brass").text
    assert "Brass Lamp" in visitor.get("/search?q=LMP-0").text
    assert "/products/brass-lamp" in visitor.get("/sitemap.xml").text


def test_price_on_request_filters_and_sorting(site: Site) -> None:
    """CB-1, CB-3: no price = "Price on request", last when sorting by price."""
    admin = site.superadmin()
    admin.page("/admin/products/new")
    for name, price, stock in [
        ("Cheap Chair", "10", "in_stock"),
        ("Grand Table", "900", "out_of_stock"),
        ("Custom Sofa", "", "on_request"),
    ]:
        saved = admin.post(
            "/admin/products",
            {"name": name, "price": price, "stock_status": stock, "status": "published"},
        )
        assert saved.status_code == 303, saved.text
    visitor = site.browser()

    def order(query: str) -> list[str]:
        html = visitor.get("/products" + query).text
        return re.findall(r'href="/products/([a-z-]+)"', html)

    assert order("?sort=price_asc") == ["cheap-chair", "grand-table", "custom-sofa"]
    assert order("?sort=price_desc") == ["grand-table", "cheap-chair", "custom-sofa"]
    assert order("?sort=name") == ["cheap-chair", "custom-sofa", "grand-table"]
    assert order("?stock=out_of_stock") == ["grand-table"]
    assert order("?sort=nonsense&stock=nonsense") != []  # unknown values fall back
    sofa = visitor.get("/products/custom-sofa").text
    assert "Price on request" in sofa and "Availability on request" in sofa


def test_draft_product_is_not_found_and_only_drafts_are_deleted(site: Site) -> None:
    """CB-2, CB-3."""
    admin = site.superadmin()
    admin.page("/admin/products/new")
    assert admin.post("/admin/products", {"name": "Hidden", "status": "draft"}).status_code == 303
    assert (
        admin.post("/admin/products", {"name": "Shown", "status": "published"}).status_code == 303
    )
    visitor = site.browser()
    assert visitor.get("/products/hidden").status_code == 404
    assert "hidden" not in visitor.get("/products").text
    admin.page("/admin/products/shown/edit")
    refused = admin.post("/admin/products/shown/delete")
    assert refused.headers["location"] == "/admin/products/shown/edit?error=product_published"
    deleted = admin.post("/admin/products/hidden/delete")
    assert deleted.headers["location"] == "/admin/products?notice=deleted"
    assert admin.get("/admin/products/hidden/edit").status_code == 404


def test_invalid_input_keeps_the_form_and_discards_uploads(site: Site) -> None:
    """CB-2: bad price, taken SKU, unknown category."""
    admin = site.superadmin()
    admin.page("/admin/products/new")
    assert admin.post("/admin/products", {"name": "First", "sku": "A-1"}).status_code == 303
    bad_price = admin.post(
        "/admin/products",
        {"name": "Second", "price": "-3"},
        files=[("cover_file", ("cover.jpg", jpeg()))],
    )
    assert bad_price.status_code == 422 and 'value="Second"' in bad_price.text
    taken = admin.post(
        "/admin/products",
        {"name": "Second", "sku": "A-1"},
        files=[("cover_file", ("cover.jpg", jpeg()))],
    )
    assert taken.status_code == 422
    unknown = admin.post(
        "/admin/products",
        {"name": "Second", "category": "missing"},
        files=[("cover_file", ("cover.jpg", jpeg()))],
    )
    assert unknown.status_code == 422
    assert _images(site) == set()  # every refused upload was removed again


def test_gallery_order_removal_and_cover_replacement(site: Site, engine: Engine) -> None:
    """CB-2: reorder, remove, replace; removed and replaced images are deleted."""
    admin = site.superadmin()
    _categories(admin)
    admin.page("/admin/products/new")
    assert _product(admin).status_code == 303
    before = _images(site)
    html = admin.page("/admin/products/brass-lamp/edit")
    side, top = _GALLERY_ID.findall(html)
    saved = admin.post(
        "/admin/products/brass-lamp",
        {
            "name": "Brass Lamp",
            "status": "published",
            "price": "1250.50",
            "gallery_id": [side, top],
            "gallery_title": ["Side view", "Top view"],
            f"gallery_order:{side}": "2",
            f"gallery_order:{top}": "1",
        },
        files=[("cover_file", ("new.jpg", jpeg(640, 480)))],
    )
    assert saved.status_code == 303, saved.text
    page = site.browser().get("/products/brass-lamp").text
    assert page.index('alt="Top view"') < page.index('alt="Side view"')
    after = _images(site)
    assert len(after) == 3 and len(before - after) == 1  # the old cover's bytes are gone

    html = admin.page("/admin/products/brass-lamp/edit")
    removed = admin.post(
        "/admin/products/brass-lamp",
        {
            "name": "Brass Lamp",
            "status": "published",
            "gallery_id": _GALLERY_ID.findall(html),
            "gallery_title": ["Top view", "Side view"],
            "gallery_remove": side,
        },
    )
    assert removed.status_code == 303
    assert len(_images(site)) == 2
    with engine.connect() as connection:
        price = connection.execute(text("SELECT price FROM products")).scalar()
    assert price is None  # a blank price field means "on request"


def test_slug_change_of_a_published_product_redirects(site: Site) -> None:
    """CB-2."""
    admin = site.superadmin()
    admin.page("/admin/products/new")
    assert admin.post("/admin/products", {"name": "Old", "status": "published"}).status_code == 303
    admin.page("/admin/products/old/edit")
    moved = admin.post("/admin/products/old", {"name": "Old", "slug": "new", "status": "published"})
    assert moved.headers["location"] == "/admin/products/new/edit?notice=saved"
    old = site.browser().get("/products/old")
    assert old.status_code == 301 and old.headers["location"] == "/products/new"


def test_a_category_used_by_a_product_cannot_be_deleted(site: Site) -> None:
    """CB-1, PB-4."""
    admin = site.superadmin()
    _categories(admin)
    admin.page("/admin/products/new")
    assert (
        admin.post("/admin/products", {"name": "Lamp", "category": "desk-lamps"}).status_code == 303
    )
    admin.page("/admin/categories")
    refused = admin.post("/admin/categories/desk-lamps/delete")
    assert "error=category_in_use" in refused.headers["location"]


def test_contact_about_a_product_is_linked_in_the_panel(site: Site, engine: Engine) -> None:
    """CB-4, PB-2."""
    admin = site.superadmin()
    admin.page("/admin/products/new")
    assert (
        admin.post(
            "/admin/products", {"name": "Brass Lamp", "sku": "L-1", "status": "published"}
        ).status_code
        == 303
    )
    assert admin.post("/admin/products", {"name": "Draft", "status": "draft"}).status_code == 303

    visitor = site.browser()
    form = visitor.page("/contact?product=brass-lamp")
    assert 'name="product" value="brass-lamp"' in form
    assert 'value="Inquiry: Brass Lamp"' in form
    sent = visitor.post(
        "/contact",
        {
            "name": "Ann",
            "email": "ann@example.com",
            "subject": "Inquiry: Brass Lamp",
            "body": "Is it dimmable?",
            "product": "brass-lamp",
        },
    )
    assert sent.status_code == 303
    # A draft or unknown product is ignored: the message is a general one.
    assert 'name="product"' not in visitor.page("/contact?product=draft")
    for slug in ("draft", "nothing"):
        general = visitor.post(
            "/contact",
            {"name": "Bo", "email": f"bo-{slug}@example.com", "body": "Hi", "product": slug},
        )
        assert general.status_code == 303
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT m.email, p.slug FROM contact_messages m"
                " LEFT JOIN products p ON p.id = m.product_id ORDER BY m.id"
            )
        ).all()
    assert [tuple(row) for row in rows] == [
        ("ann@example.com", "brass-lamp"),
        ("bo-draft@example.com", None),
        ("bo-nothing@example.com", None),
    ]

    listing = admin.page("/admin/messages?product=brass-lamp")
    assert "ann@example.com" in listing and "bo-draft@example.com" not in listing
    assert "Brass Lamp" in listing
    with engine.connect() as connection:
        message_id = connection.execute(
            text("SELECT id FROM contact_messages WHERE product_id IS NOT NULL")
        ).scalar()
    detail = admin.page(f"/admin/messages/{message_id}")
    assert 'href="/admin/products/brass-lamp/edit"' in detail and "(L-1)" in detail
    everything = admin.page("/admin/messages")
    assert "bo-draft@example.com" in everything  # PB-2: general messages stay
