"""The article editor end to end, the public site, contact form and statistics (real PostgreSQL)."""

import re

import pytest
from sqlalchemy import Engine, text

from app.web.tracking import PageViewMiddleware
from tests.integration.conftest import Browser, Site
from tests.support import MEDIA_BASE, blank_pdf, docx, jpeg, png

pytestmark = pytest.mark.integration
_DOC_ID = re.compile(r'name="doc_id" value="([^"]+)"')


def _taxonomy(admin: Browser) -> None:
    admin.page("/admin/categories")
    assert admin.post("/admin/categories", {"name": "News"}).status_code == 303
    assert admin.post("/admin/tags", {"name": "Faith"}).status_code == 303
    admin.page("/admin/authors")
    created = admin.post(
        "/admin/authors",
        {"name": "Ann Writer", "title": "Editor"},
        files=[("avatar_file", ("ann.png", png(200, 200)))],
    )
    assert created.headers["location"].endswith("notice=saved"), created.headers["location"]


def _article(admin: Browser, path: str = "/admin/articles", **fields: object):  # type: ignore[no-untyped-def]
    data: dict[str, object] = {
        "title": "Hope Today",
        "summary": "",
        "body_html": "<h1>Part</h1><p>Hello <script>alert(1)</script>world</p>",
        "status": "published",
        "category": "news",
        "tags": ["faith"],
        "author_order:ann-writer": "1",
        "new_doc_title": ["Notes"],
    }
    data.update(fields)
    files = [
        ("cover_file", ("cover.jpg", jpeg())),
        ("new_doc_file", ("notes.pdf", blank_pdf())),
    ]
    return admin.post(path, data, files=files)


def _keys(site: Site, kind: str) -> set[str]:
    return {key for key in site.storage.objects if key.startswith(kind + "/")}


def test_article_with_cover_and_document_is_published(site: Site, engine: Engine) -> None:
    admin = site.superadmin()
    _taxonomy(admin)
    admin.page("/admin/articles/new")
    response = _article(admin)
    assert response.status_code == 303, response.text
    assert response.headers["location"] == "/admin/articles/hope-today/edit?notice=saved"
    assert len(_keys(site, "image")) == 2  # avatar + cover
    assert len(_keys(site, "document")) == 1

    visitor = site.browser()
    page = visitor.get("/articles/hope-today")
    assert page.status_code == 200
    html = page.text
    assert "<h1>Hope Today</h1>" in html
    assert "<h2>Part</h2>" in html and "<script>alert" not in html  # cleaned by HtmlSanitizer
    assert f'src="{MEDIA_BASE}/image/' in html
    assert f'href="{MEDIA_BASE}/document/' in html and ">Notes</a>" in html
    assert "Ann Writer" in html and 'href="/tags/faith"' in html
    assert visitor.get("/categories/news").status_code == 200
    assert "hope-today" in visitor.get("/sitemap.xml").text
    with engine.connect() as connection:
        views = connection.execute(text("SELECT view_count FROM articles")).scalar()
    assert views == 1


def test_draft_is_not_found_on_the_public_site(site: Site) -> None:
    admin = site.superadmin()
    admin.page("/admin/articles/new")
    created = admin.post(
        "/admin/articles", {"title": "Secret Draft", "body_html": "<p>x</p>", "status": "draft"}
    )
    assert created.status_code == 303
    visitor = site.browser()
    assert visitor.get("/articles/secret-draft").status_code == 404
    assert "secret-draft" not in visitor.get("/articles").text
    assert admin.get("/admin/articles/secret-draft/edit").status_code == 200


def test_replacing_the_cover_deletes_the_old_file(site: Site) -> None:
    admin = site.superadmin()
    _taxonomy(admin)
    admin.page("/admin/articles/new")
    assert _article(admin).status_code == 303
    old_covers = _keys(site, "image") - _avatar_keys(site)
    html = admin.page("/admin/articles/hope-today/edit")
    doc_ids = _DOC_ID.findall(html)
    assert len(doc_ids) == 1
    replaced = admin.post(
        "/admin/articles/hope-today",
        {
            "title": "Hope Today",
            "body_html": "<p>new</p>",
            "status": "published",
            "doc_id": doc_ids,
            "doc_title": ["Notes"],
        },
        files=[("cover_file", ("new.jpg", jpeg(640, 480)))],
    )
    assert replaced.status_code == 303, replaced.text
    new_covers = _keys(site, "image") - _avatar_keys(site)
    assert len(old_covers) == 1 and len(new_covers) == 1
    assert old_covers.isdisjoint(new_covers)  # the old bytes are gone from the store
    assert len(_keys(site, "document")) == 1  # the kept document stays


def _avatar_keys(site: Site) -> set[str]:
    # The avatar is the PNG; covers are JPEGs.
    return {key for key in _keys(site, "image") if key.endswith(".png")}


def test_failed_save_discards_the_new_uploads(site: Site) -> None:
    admin = site.superadmin()
    admin.page("/admin/articles/new")
    response = admin.post(
        "/admin/articles",
        {"title": "Broken", "status": "published", "category": "missing"},
        files=[("cover_file", ("cover.jpg", jpeg()))],
    )
    assert response.status_code == 422
    assert site.storage.objects == {}


def test_slug_change_of_a_published_article_redirects(site: Site, engine: Engine) -> None:
    admin = site.superadmin()
    admin.page("/admin/articles/new")
    created = admin.post(
        "/admin/articles", {"title": "Old Name", "body_html": "<p>x</p>", "status": "published"}
    )
    assert created.status_code == 303
    admin.page("/admin/articles/old-name/edit")
    moved = admin.post(
        "/admin/articles/old-name",
        {"title": "Old Name", "slug": "new-name", "body_html": "<p>x</p>", "status": "published"},
    )
    assert moved.headers["location"] == "/admin/articles/new-name/edit?notice=saved"
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT source_path, target_path FROM redirects")).all()
    assert [tuple(row) for row in rows] == [("/articles/old-name", "/articles/new-name")]
    old = site.browser().get("/articles/old-name")
    assert old.status_code == 301
    assert old.headers["location"] == "/articles/new-name"
    assert site.browser().get("/articles/new-name").status_code == 200


def test_document_import_returns_title_and_clean_html(site: Site) -> None:
    admin = site.superadmin()
    admin.page("/admin/articles/new")
    response = admin.post(
        "/admin/articles/import",
        files=[("file", ("talk.docx", docx([("Title", "My Talk"), (None, "First words")])))],
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"title": "My Talk", "html": "<p>First words</p>"}
    refused = admin.post("/admin/articles/import", files=[("file", ("x.exe", b"MZ\x90 nope"))])
    assert refused.status_code == 422
    assert refused.json()["code"] == "file_type_not_allowed"


def test_media_is_served_in_development_with_its_stored_type(site: Site) -> None:
    admin = site.superadmin()
    _taxonomy(admin)
    key = next(iter(_keys(site, "image")))
    response = site.browser().get(f"/media/{key}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in response.headers["content-security-policy"]
    assert site.browser().get("/media/image/2026/01/unknown.png").status_code == 404


def test_contact_form_stores_a_message(site: Site, engine: Engine) -> None:
    visitor = site.browser()
    visitor.page("/contact")
    sent = visitor.post(
        "/contact",
        {"name": "Visitor", "email": "visitor@example.com", "subject": "Hi", "body": "Hello!"},
    )
    assert sent.status_code == 303 and sent.headers["location"] == "/contact?sent=1"
    trap = visitor.post(
        "/contact",
        {"name": "Bot", "email": "bot@example.com", "body": "spam", "website": "http://x"},
    )
    assert trap.status_code == 303
    forged = site.browser().post(
        "/contact", {"name": "X", "email": "x@example.com", "body": "y"}, csrf=False
    )
    assert forged.status_code == 403
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT name, email, body FROM contact_messages")).all()
    assert [tuple(row) for row in rows] == [("Visitor", "visitor@example.com", "Hello!")]


def test_pages_are_not_counted_and_only_filtered_clicks_reach_the_daily_totals(
    site: Site, engine: Engine
) -> None:
    """Spec 0002 CB-1 and CB-6: page views come from Cloudflare; a click counts only from a page
    of this site, never from a bot, a signed-in admin or a repeat within 2 seconds."""
    same_site = {"sec-fetch-site": "same-origin"}
    visitor = site.browser()
    assert visitor.get("/").status_code == 200
    assert visitor.client.post("/e", data={"n": "share"}, headers=same_site).status_code == 204
    assert visitor.client.post("/e", data={"n": "share"}, headers=same_site).status_code == 204
    assert visitor.client.post("/e", data={"n": "social"}).status_code == 204  # no header
    cross = {"sec-fetch-site": "cross-site"}
    assert visitor.client.post("/e", data={"n": "social"}, headers=cross).status_code == 204
    assert (
        visitor.client.post("/e", data={"n": "not-on-the-list"}, headers=same_site).status_code
        == 204
    )
    bot = site.browser()
    bot.client.headers["user-agent"] = "Googlebot/2.1"
    assert bot.client.post("/e", data={"n": "social"}, headers=same_site).status_code == 204
    admin = site.superadmin()
    assert admin.client.post("/e", data={"n": "audio-play"}, headers=same_site).status_code == 204
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT kind, name, count, visits FROM site_events_daily ORDER BY kind, name")
        ).all()
    assert [tuple(row) for row in rows] == [("click", "share", 1, 0)]


def test_the_kept_page_view_middleware_still_counts_when_added_back(
    site: Site, engine: Engine
) -> None:
    """Spec 0002 CB-1: PageViewMiddleware is not added any more, but it stays working so it can
    be turned back on (app/main.py says how)."""
    site.app.add_middleware(
        PageViewMiddleware,
        container=site.app.state.container,
        classifier=site.app.state.visitors,
        daily=site.app.state.daily_visitors,
    )
    visitor = site.browser()
    assert visitor.get("/").status_code == 200
    assert visitor.get("/").status_code == 200
    bot = site.browser()
    bot.client.headers["user-agent"] = "Googlebot/2.1"
    assert bot.get("/").status_code == 200
    site.superadmin()  # admin pages are never counted
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT kind, name, count, visits FROM site_events_daily ORDER BY kind, name")
        ).all()
    assert [tuple(row) for row in rows] == [("page", "/", 2, 1)]
