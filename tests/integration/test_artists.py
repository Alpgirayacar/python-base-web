"""Spec 0004: artists in the panel, on works and on the public site; the English shop pages."""

import re

import pytest

from tests.integration.conftest import Browser, Site
from tests.support import MEDIA_BASE, png

pytestmark = pytest.mark.integration
_INLINE = re.compile(r"<script>|<style|\sstyle=|\son[a-z]+=")


def _artist(admin: Browser, name: str, **fields: str) -> None:
    admin.page("/admin/artists")
    created = admin.post(
        "/admin/artists",
        {"name": name, "title": "Painter", "bio": f"{name} paints.", **fields},
        files=[("avatar_file", ("me.png", png(200, 200)))],
    )
    assert created.headers["location"].endswith("notice=saved"), created.headers["location"]


def _work(admin: Browser, name: str, artist: str = "", status: str = "published") -> None:
    admin.page("/admin/products/new")
    saved = admin.post("/admin/products", {"name": name, "artist": artist, "status": status})
    assert saved.status_code == 303, saved.text


def test_artists_are_managed_like_authors(site: Site) -> None:
    """CB-1, CB-2: create, edit, photo, delete; an artist with works cannot be deleted."""
    admin = site.superadmin()
    _artist(admin, "Elif Durmaz")
    listing = admin.page("/admin/artists")
    assert "Elif Durmaz" in listing and "elif-durmaz" in listing
    edit = admin.page("/admin/artists/elif-durmaz/edit")
    assert f'src="{MEDIA_BASE}/image/' in edit
    renamed = admin.post(
        "/admin/artists/elif-durmaz",
        {"name": "Elif Durmaz", "title": "Painter and printmaker", "bio": "New bio."},
    )
    assert renamed.headers["location"] == "/admin/artists/elif-durmaz/edit?notice=saved"

    _work(admin, "Harbour at Dusk", "elif-durmaz")
    admin.page("/admin/artists/elif-durmaz/edit")
    refused = admin.post("/admin/artists/elif-durmaz/delete")
    assert refused.headers["location"] == "/admin/artists/elif-durmaz/edit?error=artist_in_use"

    _artist(admin, "Nobody Yet")
    admin.page("/admin/artists/nobody-yet/edit")
    images_before = {k for k in site.storage.objects if k.startswith("image/")}
    deleted = admin.post("/admin/artists/nobody-yet/delete")
    assert deleted.headers["location"] == "/admin/artists?notice=deleted"
    images_after = {k for k in site.storage.objects if k.startswith("image/")}
    assert len(images_before - images_after) == 1  # the photo went with the artist


def test_product_form_and_list_carry_the_artist(site: Site) -> None:
    """CB-3, PB-2."""
    admin = site.superadmin()
    _artist(admin, "Marcus Hale")
    _work(admin, "Field Study 14", "marcus-hale")
    _work(admin, "Untitled")  # PB-2: no artist
    form = admin.page("/admin/products/field-study-14/edit")
    assert '<option value="marcus-hale" selected>' in form
    listing = admin.page("/admin/products?artist=marcus-hale")
    assert "Field Study 14" in listing and "Untitled" not in listing
    assert "Field Study 14" in admin.page("/admin/products?q=hale")
    unknown = admin.post("/admin/products", {"name": "X", "artist": "missing"})
    assert unknown.status_code == 422


def test_public_artist_pages_filter_and_search(site: Site) -> None:
    """CB-4: /artists, /artists/<slug>, ?artist=, search by artist, sitemap; drafts stay hidden."""
    admin = site.superadmin()
    _artist(admin, "Selin Aras")
    _artist(admin, "Only Drafts")
    _work(admin, "Fern Archive", "selin-aras")
    _work(admin, "Seed Heads", "selin-aras")
    _work(admin, "Hidden Work", "only-drafts", status="draft")
    _work(admin, "Anonymous")
    visitor = site.browser()

    artists = visitor.get("/artists").text
    assert 'href="/artists/selin-aras"' in artists
    assert "Only Drafts" not in artists  # no published work yet

    page = visitor.get("/artists/selin-aras")
    assert page.status_code == 200
    assert "<h1>Selin Aras</h1>" in page.text and "Selin Aras paints." in page.text
    assert "fern-archive" in page.text and "seed-heads" in page.text
    assert "anonymous" not in page.text
    assert visitor.get("/artists/missing").status_code == 404
    assert "hidden-work" not in visitor.get("/artists/only-drafts").text

    filtered = visitor.get("/products?artist=selin-aras").text
    assert re.findall(r'href="/products/([a-z-]+)"', filtered) == ["seed-heads", "fern-archive"]
    assert visitor.get("/products?artist=missing").status_code == 404

    card = visitor.get("/products").text
    assert "Seed Heads" in card and "</span> by Selin Aras" in card
    product = visitor.get("/products/seed-heads").text
    assert 'href="/artists/selin-aras"' in product and "About the artist" in product

    assert "Fern Archive" in visitor.get("/search?q=selin").text
    sitemap = visitor.get("/sitemap.xml").text
    assert "/artists/selin-aras" in sitemap and "/artists/only-drafts" not in sitemap


def test_public_pages_are_english_and_have_nothing_inline(site: Site) -> None:
    """CB-5: lang="en", English texts, the shared layout, CSP-safe markup."""
    admin = site.superadmin()
    _artist(admin, "Defne Kaya")
    _work(admin, "Blue Jug", "defne-kaya")
    visitor = site.browser()
    for path in [
        "/",
        "/products",
        "/products/blue-jug",
        "/artists",
        "/artists/defne-kaya",
        "/articles",
        "/contact",
        "/contact?product=blue-jug",
        "/search?q=jug",
    ]:
        response = visitor.get(path)
        assert response.status_code == 200, path
        html = response.text
        assert '<html lang="en"' in html, path
        assert 'class="brand"' in html and 'id="main-nav"' in html, path
        assert '<script src="/static/js/site.js" defer></script>' in html, path
        assert not _INLINE.search(html), (path, _INLINE.search(html))
    missing = visitor.get("/products/nothing-here")
    assert missing.status_code == 404 and "Page not found" in missing.text
    enquiry = visitor.get("/contact?product=blue-jug").text
    assert "Enquire about this work" in enquiry and "by Defne Kaya" in enquiry
    visitor.page("/contact")
    refused = visitor.post("/contact", {"name": "", "email": "x@example.com", "body": "Hi"})
    assert refused.status_code == 422 and "Please tell us your name." in refused.text
    script = visitor.get("/static/js/site.js")
    assert script.status_code == 200 and "data-menu-toggle" in script.text
