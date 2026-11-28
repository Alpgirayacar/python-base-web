"""The admin panel's layout (spec 0001: CB-5, CB-6, CB-7)."""

import re

import pytest

from tests.integration.conftest import Site

pytestmark = pytest.mark.integration

_MENU = re.compile(r'<nav id="admin-menu".*?</nav>', re.S)
_MENU_LINKS = re.compile(r'href="(/admin[^"]*)"')
_INLINE = re.compile(r"<script>|<style|\sstyle=|\son[a-z]+=")

EDITOR_MENU = [
    "/admin",
    "/admin/articles",
    "/admin/products",
    "/admin/artists",
    "/admin/categories",
    "/admin/tags",
    "/admin/authors",
]
ADMIN_MENU = [*EDITOR_MENU, "/admin/messages", "/admin/settings", "/admin/redirects"]
SUPERADMIN_MENU = [*ADMIN_MENU, "/admin/users", "/admin/audit"]


def _menu(html: str) -> list[str]:
    found = _MENU.search(html)
    assert found, "no admin menu"
    return _MENU_LINKS.findall(found.group(0))


def test_the_sign_in_page_is_a_card_without_the_menu(site: Site) -> None:
    html = site.browser().page("/admin/login")
    assert 'class="card solo-card"' in html
    assert 'href="/admin/auth/google/start"' in html
    assert 'action="/admin/auth/dev-login"' in html  # AUTH_DEV_LOGIN is on in the tests
    assert 'id="admin-menu"' not in html
    assert '<span class="brand-name">atakerarthouse</span>' in html  # APP_NAME, no site of its own
    assert '<link rel="stylesheet" href="/static/css/admin.css">' in html
    assert not _INLINE.search(html), _INLINE.search(html)


@pytest.mark.parametrize(
    ("role", "expected"),
    [("editor", EDITOR_MENU), ("admin", ADMIN_MENU), ("superadmin", SUPERADMIN_MENU)],
)
def test_the_menu_lists_only_what_the_role_may_open(
    site: Site, role: str, expected: list[str]
) -> None:
    html = site.signed_in(role).page("/admin/articles")
    assert _menu(html) == expected
    assert '<a href="/admin/articles" aria-current="page">' in html
    assert 'class="user-role"' in html and 'action="/admin/logout"' in html


def test_every_panel_page_uses_the_layout_and_nothing_inline(site: Site) -> None:
    admin = site.superadmin()
    admin.page("/admin/tags")
    admin.post("/admin/tags", {"name": "Faith"})
    for path in [
        "/admin",
        "/admin/articles",
        "/admin/articles/new",
        "/admin/products",
        "/admin/products/new",
        "/admin/artists",
        "/admin/categories",
        "/admin/tags",
        "/admin/tags/faith/edit",
        "/admin/authors",
        "/admin/messages",
        "/admin/settings",
        "/admin/redirects",
        "/admin/users",
        "/admin/audit",
    ]:
        html = admin.page(path)
        assert 'class="shell"' in html and 'id="admin-menu"' in html, path
        assert '<span class="brand-name">atakerarthouse</span>' in html, path
        assert '<script src="/static/js/admin.js"></script>' in html, path
        assert not _INLINE.search(html), (path, _INLINE.search(html))


def test_the_stylesheet_and_menu_script_are_served(site: Site) -> None:
    browser = site.browser()
    css = browser.get("/static/css/admin.css")
    assert css.status_code == 200 and "--brand: #6b5b45" in css.text
    assert "@font-face" not in css.text  # system fonts: nothing to download
    script = browser.get("/static/js/admin.js")
    assert script.status_code == 200 and "menu-toggle" in script.text
